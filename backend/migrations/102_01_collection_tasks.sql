-- 只有通过管理接口创建的任务才交给后台执行器，原 CLI 和离线导入不受影响。
CREATE TABLE collection_job (
  task_id BIGINT UNSIGNED NOT NULL PRIMARY KEY,
  actor_id BIGINT UNSIGNED NOT NULL,
  request_key VARCHAR(100) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  source_key VARCHAR(32) NOT NULL,
  page_data JSON NULL,
  UNIQUE KEY uq_collection_request (actor_id, request_key),
  FOREIGN KEY (task_id) REFERENCES ingestion_task(id),
  FOREIGN KEY (actor_id) REFERENCES account(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE collection_command (
  task_id BIGINT UNSIGNED NOT NULL,
  actor_id BIGINT UNSIGNED NOT NULL,
  command_key VARCHAR(100) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  action VARCHAR(20) NOT NULL,
  expected_version BIGINT UNSIGNED NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (task_id, actor_id, command_key),
  FOREIGN KEY (task_id) REFERENCES collection_job(task_id),
  FOREIGN KEY (actor_id) REFERENCES account(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
