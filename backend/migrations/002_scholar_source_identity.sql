-- Source identity is distinct from an unverified name or a portal claim.
CREATE TABLE scholar_identifier (
    source_id BIGINT UNSIGNED NOT NULL,
    external_id VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    scholar_id BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (source_id, external_id),
    KEY ix_identifier_scholar (scholar_id),
    CONSTRAINT fk_identifier_source FOREIGN KEY (source_id) REFERENCES data_source(id),
    CONSTRAINT fk_identifier_scholar FOREIGN KEY (scholar_id) REFERENCES scholar(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
