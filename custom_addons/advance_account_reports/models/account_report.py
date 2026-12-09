import re
from ast import literal_eval

from odoo import models
from odoo.tools import SQL

# Extra subformulas for the domain engine, splitting each journal item by its analytic distribution:
#   analytic_sum(<domain on account.analytic.account>)  = balance * % distributed to matching analytic accounts
#   analytic_rest(<domain>)                             = balance - analytic_sum(<domain>)  (incl. items without analytic)
# Optional leading '-' negates (for income). Example: analytic_sum([('plan_id', 'child_of', 6)])
ANALYTIC_SUBFORMULA_REGEX = re.compile(r"^(?P<sign>-?)analytic_(?P<mode>sum|rest)\((?P<domain>.*)\)$", re.DOTALL)


class AccountReport(models.Model):
    _inherit = 'account.report'

    def _report_engine_domain(self, options, date_scope, formulas_dict, current_groupby, warnings=None):
        rslt = super()._report_engine_domain(options, date_scope, formulas_dict, current_groupby, warnings=warnings)
        Analytic = self.env['account.analytic.account'].with_context(active_test=False)
        for formula, expressions in formulas_dict.items():
            subformulas = {
                sub: match for sub in set(expressions.mapped('subformula'))
                if (match := ANALYTIC_SUBFORMULA_REGEX.match((sub or '').strip()))
            }
            if not subformulas:
                continue
            query = self._get_report_query(options, date_scope, domain=literal_eval(formula))
            groupby_sql = query.table[current_groupby] if current_groupby else None
            if groupby_sql:
                query.groupby = groupby_sql
            selects = [
                SQL('COALESCE(SUM(%s), 0.0) AS total', query.table.consolidation_balance),
                SQL('%s AS grouping_key', groupby_sql) if groupby_sql else SQL('NULL AS grouping_key'),
            ]
            for i, match in enumerate(subformulas.values()):
                analytic_ids = tuple(Analytic.search(literal_eval(match['domain'])).ids) or (0,)
                share = SQL("""
                    COALESCE((
                        SELECT SUM(dist.value::float)
                          FROM jsonb_each_text(%(distribution)s) AS dist(key, value)
                         WHERE EXISTS (SELECT 1 FROM regexp_split_to_table(dist.key, ',') AS acc(id)
                                        WHERE acc.id::int IN %(ids)s)
                    ), 0) / 100
                """, distribution=query.table.analytic_distribution, ids=analytic_ids)
                selects.append(SQL('COALESCE(SUM(%s * %s), 0.0) AS %s', query.table.consolidation_balance, share, SQL.identifier(f'part_{i}')))

            values = {}  # {grouping_key: {subformula: value}}
            for row in self.env.execute_query_dict(query.select(*selects)):
                vals = values[row['grouping_key']] = {}
                for i, (sub, match) in enumerate(subformulas.items()):
                    part = row[f'part_{i}'] if match['mode'] == 'sum' else row['total'] - row[f'part_{i}']
                    vals[sub] = -part if match['sign'] else part
            zero = dict.fromkeys(subformulas, 0.0)
            for expression in expressions:
                res = rslt[expression]
                if current_groupby:
                    rslt[expression] = [(key, {**vals, **values.get(key, zero)}) for key, vals in res]
                else:
                    rslt[expression] = {**res, **values.get(None, zero)}
        return rslt

    def _init_options_float_rounding(self, options, previous_options):
        """ Percentages default to 1 decimal: 0.04% shows as 0.0% and, with blank_if_zero, as blank. Use 2. """
        if 'percentage' in self.line_ids.expression_ids.mapped('figure_type'):
            options['float_rounding'] = 2

    def _init_options_consolidation(self, options, previous_options):
        """ Multi-company 'consolidation' inserts an account_code level above account_id; when that level is
        expanded, its code filter also applies to the % denominator (e.g. revenue), giving 0 => blank %.
        Disabled for reports with percentage expressions on grouped lines.
        ponytail: assumes companies share the CoA (JPP does); if codes diverge per company, accounts just show
        separately instead of merged by code. Upgrade: compute denominators without the parent group filter.
        """
        super()._init_options_consolidation(options, previous_options)
        if any(line.user_groupby and 'percentage' in line.expression_ids.mapped('figure_type') for line in self.line_ids):
            options['show_consolidation'] = options['consolidation'] = False

    def _aggregation_compute_formula_result(self, col_group_options, expression, current_groupby, date_scope_eval_dict, parsed_terms, sum_children_formula_cache):
        """ Percentage aggregations on a grouped line (e.g. groupby account_id).

        Standard behaviour evaluates every term per grouping key, so in `X.balance / REV.balance * 100`
        the denominator is REV's value *for that same account* (usually 0), and keys coming from
        other lines leak in as extra sub-lines. Here, terms of other lines are replaced by their
        total over all keys, and only the keys of the expression's own line are kept.
        """
        if not current_groupby or expression.figure_type != 'percentage' or expression.id in date_scope_eval_dict:
            return super()._aggregation_compute_formula_result(col_group_options, expression, current_groupby, date_scope_eval_dict, parsed_terms, sum_children_formula_cache)

        formula = re.sub(r'\s+', ' ', expression.formula) if expression.formula != 'sum_children' else sum_children_formula_cache[expression]
        terms = parsed_terms[expression, formula]
        Expression = self.env['account.report.expression']
        own_keys = {}  # ordered set
        foreign = []
        for term in terms:
            res = date_scope_eval_dict.get(term['expression_id'])
            if res is None:
                continue  # super() raises the proper error
            if Expression.browse(term['expression_id']).report_line_id == expression.report_line_id:
                own_keys.update(dict.fromkeys(key for key, _val in res['value']))
            else:
                foreign.append((term['expression_id'], res))

        # ponytail: total = sum of the denominator's grouped values; assumes its groupby isn't truncated
        # by the "load more" limit (fine for P&L-size account lists).
        patched = dict(date_scope_eval_dict)
        for expr_id, res in foreign:
            total = sum(val or 0.0 for _key, val in res['value'])
            patched[expr_id] = {'value': [(key, total) for key in own_keys], 'sublines_info': res['sublines_info']}
        return super()._aggregation_compute_formula_result(col_group_options, expression, current_groupby, patched, parsed_terms, sum_children_formula_cache)
