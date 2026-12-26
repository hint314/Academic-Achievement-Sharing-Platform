-- 独立 MySQL 8 检索实验库专用。先暂停写入，用逐条检查错误的客户端执行。
-- 全新安装一次。首次构建与再次刷新都使用 refresh_search.sql。
CREATE TABLE search_page (
    id BIGINT UNSIGNED PRIMARY KEY,
    year SMALLINT UNSIGNED NULL,
    terms MEDIUMTEXT NOT NULL,
    -- 短文本走可变长列，长署名仍按完整原文匹配。
    short_terms VARCHAR(1024) GENERATED ALWAYS AS (IF(CHAR_LENGTH(terms)<=1024,terms,NULL)) STORED,
    INDEX ix_short_probe (short_terms(1)),
    ascii_only BOOLEAN GENERATED ALWAYS AS (LENGTH(terms) = CHAR_LENGTH(terms)) STORED,
    INDEX ix_page_year (year DESC, id ASC)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE search_epoch (
    id TINYINT PRIMARY KEY,
    ready BOOLEAN NOT NULL
) ENGINE=InnoDB;
INSERT INTO search_epoch VALUES (1, FALSE);

-- 纯 ASCII 的小写映射不改变原有不区分大小写的匹配。其他字符保留原文。
CREATE TRIGGER fold_search_page BEFORE INSERT ON search_page FOR EACH ROW
SET NEW.terms = IF(LENGTH(NEW.terms) = CHAR_LENGTH(NEW.terms), LOWER(NEW.terms), NEW.terms);

-- 按成果去重，不能为失效队列加指向业务表的外键，否则删除后无法清理旧索引。
CREATE TABLE search_dirty (id BIGINT UNSIGNED PRIMARY KEY) ENGINE=InnoDB;

-- 全量与增量共用同一套许可、合并和作者规则。禁止给 API 账号额外写权限。
CREATE SQL SECURITY INVOKER VIEW search_projection AS
SELECT a.id, a.year, CONCAT_WS(CHAR(10), a.title, (
    SELECT GROUP_CONCAT(s.name SEPARATOR 0x0A)
    FROM achievement_scholar au JOIN scholar s ON s.id = au.scholar_id
    WHERE au.achievement_id = a.id
)) AS terms
FROM achievement a
WHERE a.publication_status = 'PUBLISHED' AND a.merged_into_id IS NULL
AND EXISTS (
    SELECT 1 FROM achievement_source l
    JOIN source_record r ON r.id = l.source_record_id
    JOIN data_source d ON d.id = r.source_id
    WHERE l.achievement_id = a.id AND d.license_status = 'APPROVED'
);

CREATE TRIGGER invalidate_achievement_insert AFTER INSERT ON achievement FOR EACH ROW
REPLACE INTO search_dirty (id) VALUES (NEW.id);
CREATE TRIGGER invalidate_achievement_update AFTER UPDATE ON achievement FOR EACH ROW
REPLACE INTO search_dirty (id) VALUES (OLD.id), (NEW.id);
CREATE TRIGGER invalidate_achievement_delete AFTER DELETE ON achievement FOR EACH ROW
REPLACE INTO search_dirty (id) VALUES (OLD.id);
CREATE TRIGGER invalidate_achievement_source_insert AFTER INSERT ON achievement_source FOR EACH ROW
REPLACE INTO search_dirty (id) VALUES (NEW.achievement_id);
CREATE TRIGGER invalidate_achievement_source_update AFTER UPDATE ON achievement_source FOR EACH ROW
REPLACE INTO search_dirty (id) VALUES (OLD.achievement_id), (NEW.achievement_id);
CREATE TRIGGER invalidate_achievement_source_delete AFTER DELETE ON achievement_source FOR EACH ROW
REPLACE INTO search_dirty (id) VALUES (OLD.achievement_id);
CREATE TRIGGER invalidate_achievement_scholar_insert AFTER INSERT ON achievement_scholar FOR EACH ROW
REPLACE INTO search_dirty (id) VALUES (NEW.achievement_id);
CREATE TRIGGER invalidate_achievement_scholar_update AFTER UPDATE ON achievement_scholar FOR EACH ROW
REPLACE INTO search_dirty (id) VALUES (OLD.achievement_id), (NEW.achievement_id);
CREATE TRIGGER invalidate_achievement_scholar_delete AFTER DELETE ON achievement_scholar FOR EACH ROW
REPLACE INTO search_dirty (id) VALUES (OLD.achievement_id);
CREATE TRIGGER invalidate_source_record_update AFTER UPDATE ON source_record FOR EACH ROW
REPLACE INTO search_dirty (id)
SELECT achievement_id FROM achievement_source
WHERE source_record_id = OLD.id AND OLD.source_id <> NEW.source_id;
CREATE TRIGGER invalidate_scholar_update AFTER UPDATE ON scholar FOR EACH ROW
REPLACE INTO search_dirty (id)
SELECT achievement_id FROM achievement_scholar
WHERE scholar_id = OLD.id AND BINARY OLD.name <> BINARY NEW.name;
CREATE TRIGGER invalidate_data_source_update AFTER UPDATE ON data_source FOR EACH ROW
UPDATE search_epoch SET ready = FALSE
WHERE id = 1 AND ready AND OLD.license_status <> NEW.license_status;

-- 只向普通读账号返回就绪标志，不授予查看或修改触发器的权限。
CREATE FUNCTION search_guard_present() RETURNS BOOLEAN READS SQL DATA SQL SECURITY DEFINER
RETURN (
    SELECT COUNT(*) FROM information_schema.triggers
    WHERE trigger_schema = DATABASE() AND trigger_name IN (
        'fold_search_page',
        'invalidate_achievement_insert',
        'invalidate_achievement_update',
        'invalidate_achievement_delete',
        'invalidate_achievement_source_insert',
        'invalidate_achievement_source_update',
        'invalidate_achievement_source_delete',
        'invalidate_achievement_scholar_insert',
        'invalidate_achievement_scholar_update',
        'invalidate_achievement_scholar_delete',
        'invalidate_source_record_update',
        'invalidate_scholar_update',
        'invalidate_data_source_update'
    )
) = 13;

CREATE SQL SECURITY DEFINER VIEW search_available AS
SELECT ready AND NOT EXISTS (SELECT 1 FROM search_dirty) AND search_guard_present() AS usable FROM search_epoch WHERE id = 1;
