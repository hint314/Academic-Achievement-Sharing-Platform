-- 仅手工安装，先核对同名和等价索引。无法在线执行时直接失败。
SET SESSION lock_wait_timeout = 3;
ALTER TABLE achievement ADD INDEX ix_type_latest
    (achievement_type, publication_status, merged_into_id, year DESC, id ASC),
    ALGORITHM=INPLACE, LOCK=NONE;
