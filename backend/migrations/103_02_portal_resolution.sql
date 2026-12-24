CREATE TABLE portal_resolution (
  request_id BIGINT UNSIGNED PRIMARY KEY,
  achievement_id BIGINT UNSIGNED NULL,
  reviewer_id BIGINT UNSIGNED NOT NULL,
  reason VARCHAR(500) NOT NULL,
  resolved_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  FOREIGN KEY (request_id) REFERENCES portal_request(id),
  FOREIGN KEY (achievement_id) REFERENCES achievement(id),
  FOREIGN KEY (reviewer_id) REFERENCES account(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
