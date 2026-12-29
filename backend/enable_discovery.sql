-- 仅供独立测试库。先安装 enable_statistics_cache.sql，停写安装，失败后重建实验库。
CREATE INDEX ix_guest_field_options ON research_field (name, id, active, code);
CREATE TABLE discovery_state (
  id TINYINT PRIMARY KEY,
  epoch BIGINT UNSIGNED NOT NULL,
  changes DECIMAL(32,0) NOT NULL
) ENGINE=InnoDB;

CREATE TABLE discovery_scholar (
  id BIGINT UNSIGNED PRIMARY KEY,
  name VARCHAR(100) NOT NULL,
  n BIGINT UNSIGNED NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE discovery_dimension (
  id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  achievement_type VARCHAR(32) NOT NULL,
  year SMALLINT UNSIGNED NULL,
  primary_field_id BIGINT UNSIGNED NULL,
  n BIGINT UNSIGNED NOT NULL
) ENGINE=InnoDB;

CREATE TABLE discovery_rank (
  id BIGINT UNSIGNED PRIMARY KEY,
  name VARCHAR(255) NOT NULL,
  n BIGINT UNSIGNED NOT NULL,
  position BIGINT UNSIGNED NOT NULL,
  total BIGINT UNSIGNED NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 对外键约束下不能独立改变可见结果的新增和删除，依赖对应关联表的版本。
CREATE TRIGGER rev_scholar_update AFTER UPDATE ON scholar
FOR EACH ROW INSERT INTO public_revision (slot, revision) VALUES (MOD(CONNECTION_ID(), 1024), 1)
ON DUPLICATE KEY UPDATE revision = revision + 1;

CREATE TRIGGER rev_institution_update AFTER UPDATE ON institution
FOR EACH ROW INSERT INTO public_revision (slot, revision) VALUES (MOD(CONNECTION_ID(), 1024), 1)
ON DUPLICATE KEY UPDATE revision = revision + 1;

CREATE TRIGGER rev_scholar_portal_insert AFTER INSERT ON scholar_portal
FOR EACH ROW INSERT INTO public_revision (slot, revision) VALUES (MOD(CONNECTION_ID(), 1024), 1)
ON DUPLICATE KEY UPDATE revision = revision + 1;

CREATE TRIGGER rev_scholar_portal_update AFTER UPDATE ON scholar_portal
FOR EACH ROW INSERT INTO public_revision (slot, revision) VALUES (MOD(CONNECTION_ID(), 1024), 1)
ON DUPLICATE KEY UPDATE revision = revision + 1;

CREATE TRIGGER rev_scholar_portal_delete AFTER DELETE ON scholar_portal
FOR EACH ROW INSERT INTO public_revision (slot, revision) VALUES (MOD(CONNECTION_ID(), 1024), 1)
ON DUPLICATE KEY UPDATE revision = revision + 1;

CREATE TRIGGER rev_achievement_scholar_insert AFTER INSERT ON achievement_scholar
FOR EACH ROW INSERT INTO public_revision (slot, revision) VALUES (MOD(CONNECTION_ID(), 1024), 1)
ON DUPLICATE KEY UPDATE revision = revision + 1;

CREATE TRIGGER rev_achievement_scholar_update AFTER UPDATE ON achievement_scholar
FOR EACH ROW INSERT INTO public_revision (slot, revision) VALUES (MOD(CONNECTION_ID(), 1024), 1)
ON DUPLICATE KEY UPDATE revision = revision + 1;

CREATE TRIGGER rev_achievement_scholar_delete AFTER DELETE ON achievement_scholar
FOR EACH ROW INSERT INTO public_revision (slot, revision) VALUES (MOD(CONNECTION_ID(), 1024), 1)
ON DUPLICATE KEY UPDATE revision = revision + 1;

CREATE TRIGGER rev_contribution_institution_insert AFTER INSERT ON contribution_institution
FOR EACH ROW INSERT INTO public_revision (slot, revision) VALUES (MOD(CONNECTION_ID(), 1024), 1)
ON DUPLICATE KEY UPDATE revision = revision + 1;

CREATE TRIGGER rev_contribution_institution_update AFTER UPDATE ON contribution_institution
FOR EACH ROW INSERT INTO public_revision (slot, revision) VALUES (MOD(CONNECTION_ID(), 1024), 1)
ON DUPLICATE KEY UPDATE revision = revision + 1;

CREATE TRIGGER rev_contribution_institution_delete AFTER DELETE ON contribution_institution
FOR EACH ROW INSERT INTO public_revision (slot, revision) VALUES (MOD(CONNECTION_ID(), 1024), 1)
ON DUPLICATE KEY UPDATE revision = revision + 1;

-- 只暴露完整安装的版本，读账号不需要查看触发器定义。
CREATE FUNCTION discovery_guard_present() RETURNS BOOLEAN READS SQL DATA SQL SECURITY DEFINER
RETURN (
    SELECT COUNT(*) FROM information_schema.triggers
    WHERE trigger_schema = DATABASE() AND trigger_name IN (
        'rev_achievement_source_insert',
        'rev_achievement_source_update',
        'rev_achievement_source_delete',
        'rev_achievement_update',
        'rev_source_record_update',
        'rev_data_source_update',
        'rev_research_field_update',
        'rev_scholar_update',
        'rev_institution_update',
        'rev_scholar_portal_insert',
        'rev_scholar_portal_update',
        'rev_scholar_portal_delete',
        'rev_achievement_scholar_insert',
        'rev_achievement_scholar_update',
        'rev_achievement_scholar_delete',
        'rev_contribution_institution_insert',
        'rev_contribution_institution_update',
        'rev_contribution_institution_delete'
    )
) = 18;

CREATE SQL SECURITY DEFINER VIEW discovery_revision AS
SELECT MAX(IF(slot=1024, revision, NULL)) AS epoch,
       SUM(IF(slot=1024, 0, revision)) AS changes
FROM public_revision
HAVING discovery_guard_present();
