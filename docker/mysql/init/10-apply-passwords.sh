#!/usr/bin/env bash
# 由 MySQL 官方 entrypoint 在初始化 SQL 之后执行；真实口令只来自容器环境变量。
set -euo pipefail

: "${CDA_MYSQL_MAIN_PASSWORD:?CDA_MYSQL_MAIN_PASSWORD 未设置}"
: "${CDA_MYSQL_MAIN_MIGRATION_PASSWORD:?CDA_MYSQL_MAIN_MIGRATION_PASSWORD 未设置}"
: "${CDA_MYSQL_TEST_PASSWORD:?CDA_MYSQL_TEST_PASSWORD 未设置}"
: "${CDA_MYSQL_TEST_MIGRATION_PASSWORD:?CDA_MYSQL_TEST_MIGRATION_PASSWORD 未设置}"
: "${CDA_MYSQL_SCRATCH_PASSWORD:?CDA_MYSQL_SCRATCH_PASSWORD 未设置}"
: "${CDA_MYSQL_SCRATCH_MIGRATION_PASSWORD:?CDA_MYSQL_SCRATCH_MIGRATION_PASSWORD 未设置}"
: "${MYSQL_ROOT_PASSWORD:?MYSQL_ROOT_PASSWORD 未设置}"

sql_quote() {
    local value=$1
    value=${value//\\/\\\\}
    value=${value//\'/\'\'}
    printf "'%s'" "$value"
}

# 通过 stdin 传递 SQL，避免把口令拼进进程参数；容器初始化期间不开放网络连接。
{
    printf "ALTER USER 'cda_main_runtime'@'%%' IDENTIFIED BY %s;\n" \
        "$(sql_quote "$CDA_MYSQL_MAIN_PASSWORD")"
    printf "ALTER USER 'cda_main_migrate'@'%%' IDENTIFIED BY %s;\n" \
        "$(sql_quote "$CDA_MYSQL_MAIN_MIGRATION_PASSWORD")"
    printf "ALTER USER 'cda_test_runtime'@'%%' IDENTIFIED BY %s;\n" \
        "$(sql_quote "$CDA_MYSQL_TEST_PASSWORD")"
    printf "ALTER USER 'cda_test_migrate'@'%%' IDENTIFIED BY %s;\n" \
        "$(sql_quote "$CDA_MYSQL_TEST_MIGRATION_PASSWORD")"
    printf "ALTER USER 'cda_scratch_runtime'@'%%' IDENTIFIED BY %s;\n" \
        "$(sql_quote "$CDA_MYSQL_SCRATCH_PASSWORD")"
    printf "ALTER USER 'cda_scratch_migrate'@'%%' IDENTIFIED BY %s;\n" \
        "$(sql_quote "$CDA_MYSQL_SCRATCH_MIGRATION_PASSWORD")"
} | MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql \
    --protocol=socket \
    --user=root \
    --default-character-set=utf8mb4 \
    --batch
