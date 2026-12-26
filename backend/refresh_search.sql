-- 在暂停写入的独立库中执行。出错立即回滚并停止，勿强制继续。
SET SESSION group_concat_max_len = 16777215;
START TRANSACTION;
UPDATE search_epoch SET ready = FALSE WHERE id = 1;
DELETE FROM search_page;
INSERT INTO search_page (id, year, terms)
SELECT id, year, terms FROM search_projection;
UPDATE search_epoch SET ready = (@@warning_count = 0) WHERE id = 1;
DELETE FROM search_dirty;
COMMIT;
