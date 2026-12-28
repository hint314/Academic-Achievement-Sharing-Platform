-- 仅供独立验收库在完成迁移后显式安装。业务用户不得持有 DROP、ALTER、TRIGGER 或授权权限。
CREATE TRIGGER audit_block_update BEFORE UPDATE ON audit_log
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'audit_log is append only';
CREATE TRIGGER audit_block_delete BEFORE DELETE ON audit_log
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'audit_log is append only';
