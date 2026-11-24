-- ChipDesign Agent 单实例三 profile 初始化。
--
-- 安全约束：
-- * 本文件只允许出现占位密码，真实口令由 10-apply-passwords.sh 从容器环境变量写入；
-- * 初始化脚本运行期间 MySQL 跳过网络监听，占位账号不会暴露给应用；
-- * main 运行账号只有 DML；main 迁移账号单独授予 schema 内 DDL；
-- * test/scratch 运行账号按契约可 DDL，便于显式迁移和测试重建。

CREATE DATABASE IF NOT EXISTS `cda_main`
    CHARACTER SET utf8mb4 COLLATE utf8mb4_bin;
CREATE DATABASE IF NOT EXISTS `cda_test`
    CHARACTER SET utf8mb4 COLLATE utf8mb4_bin;
CREATE DATABASE IF NOT EXISTS `cda_scratch`
    CHARACTER SET utf8mb4 COLLATE utf8mb4_bin;

CREATE USER IF NOT EXISTS 'cda_main_runtime'@'%'
    IDENTIFIED WITH caching_sha2_password BY '__CDA_MYSQL_MAIN_PASSWORD__';
CREATE USER IF NOT EXISTS 'cda_main_migrate'@'%'
    IDENTIFIED WITH caching_sha2_password BY '__CDA_MYSQL_MAIN_MIGRATION_PASSWORD__';
CREATE USER IF NOT EXISTS 'cda_test_runtime'@'%'
    IDENTIFIED WITH caching_sha2_password BY '__CDA_MYSQL_TEST_PASSWORD__';
CREATE USER IF NOT EXISTS 'cda_test_migrate'@'%'
    IDENTIFIED WITH caching_sha2_password BY '__CDA_MYSQL_TEST_MIGRATION_PASSWORD__';
CREATE USER IF NOT EXISTS 'cda_scratch_runtime'@'%'
    IDENTIFIED WITH caching_sha2_password BY '__CDA_MYSQL_SCRATCH_PASSWORD__';
CREATE USER IF NOT EXISTS 'cda_scratch_migrate'@'%'
    IDENTIFIED WITH caching_sha2_password BY '__CDA_MYSQL_SCRATCH_MIGRATION_PASSWORD__';

GRANT SELECT, INSERT, UPDATE, DELETE ON `cda_main`.*
    TO 'cda_main_runtime'@'%';
GRANT ALL PRIVILEGES ON `cda_main`.*
    TO 'cda_main_migrate'@'%';

GRANT ALL PRIVILEGES ON `cda_test`.*
    TO 'cda_test_runtime'@'%';
GRANT ALL PRIVILEGES ON `cda_test`.*
    TO 'cda_test_migrate'@'%';

GRANT ALL PRIVILEGES ON `cda_scratch`.*
    TO 'cda_scratch_runtime'@'%';
GRANT ALL PRIVILEGES ON `cda_scratch`.*
    TO 'cda_scratch_migrate'@'%';
