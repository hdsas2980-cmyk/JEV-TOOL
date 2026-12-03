import {formatDialect, mysql, transactsql, sqlite} from 'sql-formatter';
export function formatSql(text, driver) {
  return formatDialect(text, {dialect:driver==='sqlite'?sqlite:driver==='mysql'?mysql:transactsql,tabWidth:2,keywordCase:'upper',paramTypes:{named:[':']}});
}
