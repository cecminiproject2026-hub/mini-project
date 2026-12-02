-- Apply once to an existing database before deploying GitHub repository references.
-- Fresh databases receive this table from database/schema.sql.
CREATE TABLE IF NOT EXISTS project_repository_references (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 project_id BIGINT NOT NULL,
 github_repo_id BIGINT NOT NULL,
 repository_data JSON NOT NULL,
 saved_by BIGINT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE KEY unique_project_github_repository (project_id, github_repo_id),
 INDEX idx_repository_references_project_created (project_id, created_at, id),
 FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
 FOREIGN KEY(saved_by) REFERENCES users(id) ON DELETE SET NULL
);
