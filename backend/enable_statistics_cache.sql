-- 可选实验脚本，仅用于隔离库，不随应用迁移执行。
-- 按写连接分散锁。计数随业务事务提交或回滚，所有槽的总和即版本。
CREATE TABLE public_revision (
  slot SMALLINT UNSIGNED NOT NULL PRIMARY KEY,
  revision BIGINT UNSIGNED NOT NULL
) ENGINE=InnoDB;

-- 由有权创建触发器的管理员在维护窗口单独安装。仅在全部成功后启用。
-- 外键限制删除，新增成果只有建立来源关联后才可能公开。
CREATE TRIGGER rev_achievement_source_insert AFTER INSERT ON achievement_source
FOR EACH ROW INSERT INTO public_revision (slot, revision) VALUES (MOD(CONNECTION_ID(), 1024), 1)
ON DUPLICATE KEY UPDATE revision = revision + 1;

CREATE TRIGGER rev_achievement_source_update AFTER UPDATE ON achievement_source
FOR EACH ROW INSERT INTO public_revision (slot, revision) VALUES (MOD(CONNECTION_ID(), 1024), 1)
ON DUPLICATE KEY UPDATE revision = revision + 1;

CREATE TRIGGER rev_achievement_source_delete AFTER DELETE ON achievement_source
FOR EACH ROW INSERT INTO public_revision (slot, revision) VALUES (MOD(CONNECTION_ID(), 1024), 1)
ON DUPLICATE KEY UPDATE revision = revision + 1;

CREATE TRIGGER rev_achievement_update AFTER UPDATE ON achievement
FOR EACH ROW INSERT INTO public_revision (slot, revision) VALUES (MOD(CONNECTION_ID(), 1024), 1)
ON DUPLICATE KEY UPDATE revision = revision + 1;

CREATE TRIGGER rev_source_record_update AFTER UPDATE ON source_record
FOR EACH ROW INSERT INTO public_revision (slot, revision) VALUES (MOD(CONNECTION_ID(), 1024), 1)
ON DUPLICATE KEY UPDATE revision = revision + 1;

CREATE TRIGGER rev_data_source_update AFTER UPDATE ON data_source
FOR EACH ROW INSERT INTO public_revision (slot, revision) VALUES (MOD(CONNECTION_ID(), 1024), 1)
ON DUPLICATE KEY UPDATE revision = revision + 1;

CREATE TRIGGER rev_research_field_update AFTER UPDATE ON research_field
FOR EACH ROW INSERT INTO public_revision (slot, revision) VALUES (MOD(CONNECTION_ID(), 1024), 1)
ON DUPLICATE KEY UPDATE revision = revision + 1;

-- 保留槽 1024 仅标识此次安装，防止重装后与历史快照碰撞。
INSERT INTO public_revision (slot, revision) VALUES (1024, UUID_SHORT());
