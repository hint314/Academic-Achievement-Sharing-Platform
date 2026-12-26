-- 仅用于空白索引配置的隔离检索库，已有同名索引时先核对定义，勿重复创建。
CREATE INDEX ix_public_newest ON achievement (publication_status, merged_into_id, year DESC, id ASC);
