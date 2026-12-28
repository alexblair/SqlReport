"""
db.py — 数据库层（兼容适配层）

职责：
作为 config_db.py 和 query_executor.py 的转发层，保持所有现有
导入路径兼容。新代码应直接导入 config_db 或 query_executor。
"""

# 从 config_db 导入所有配置数据库函数
from config_db import (  # noqa: F401, F403
    _get_db_config, _get_engine, _connect_sqlite,
    get_config_db, _get_schema_sql, init_db,
    _init_sqlite_migrations, _init_mysql_migrations,
    _SQLITE_SCHEMA, _MYSQL_SCHEMA,
    add_pool, get_pool, get_all_pools, update_pool, delete_pool, move_pool,
    add_proxy, get_proxy, get_all_proxies, update_proxy, delete_proxy,
    move_proxy, count_pools_by_proxy,
    add_user, get_user, get_user_by_id, get_all_users, update_user, delete_user,
    add_report, get_report, get_all_reports, update_report, delete_report,
    batch_delete_reports,
    list_report_presets, get_report_preset, add_report_preset,
    rename_report_preset, delete_report_preset, delete_report_presets_by_report,
    delete_report_presets_by_ids,
    move_report, batch_update_report_pool, batch_update_report_cache,
    batch_update_report_keepalive,
    add_category, get_category, get_all_categories, update_category,
    delete_category, move_category,
    get_reports_by_category, get_reports, move_report_to_category,
    get_category_tree, get_parent_categories, batch_set_report_category,
    add_session, get_session, remove_session, get_all_sessions, clear_sessions,
    delete_expired_sessions, delete_sessions_for_user, count_reports_by_pool,
    add_api_endpoint, get_api_endpoint, get_api_endpoint_by_path,
    get_api_endpoints_by_report, get_all_api_endpoints,
    count_api_endpoints_by_report,
    update_api_endpoint, delete_api_endpoint, delete_api_endpoints_by_report,
    upsert_schedule, get_schedule, get_schedule_by_report, get_all_schedules,
    get_schedule_reports, get_due_schedules,
    set_schedule_enabled, delete_schedule, mark_schedule_result,
    get_api_key, list_api_keys, add_api_key, delete_api_key,
    set_api_key_enabled, get_api_key_counts,
    QUALITY_SETTINGS_DEFAULTS,
    get_quality_settings, update_quality_settings,
    get_pool_quality_config, resolve_quality_thresholds,
    update_pool_quality_config,
    get_quality_rules, get_quality_rule, save_quality_rule,
    delete_quality_rule, get_quality_rule_report_ids,
)

# 从 query_executor 导入 MySQL 查询执行函数
from query_executor import (  # noqa: F401, F403
    _MySQLRow, _MySQLCursor, _MySQLConnection, _ConfigConnection,
    _connect_mysql_config,
    create_mysql_connection, create_fresh_mysql_connection, _split_sql_statements,
    execute_mysql_query, execute_mysql_query_timed,
    classify_sql_statement, sql_has_write_statement, clear_pools,
)

# 从 audit_db 导入审计日志函数
from audit_db import (  # noqa: F401, F403
    get_audit_db, init_audit_db,
    insert_audit_log, query_audit_logs, count_audit_logs,
    export_audit_logs, delete_audit_logs,
)
