-- Apply once to an existing database before deploying hardware scenario persistence.
-- Fresh databases receive this table from database/schema.sql.
CREATE TABLE IF NOT EXISTS project_hardware_scenarios (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 project_id BIGINT NOT NULL,
 scenario_name VARCHAR(200) NOT NULL,
 scenario_data JSON NOT NULL,
 created_by BIGINT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_hardware_scenarios_project_created (project_id, created_at, id),
 FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
 FOREIGN KEY(created_by) REFERENCES users(id) ON DELETE SET NULL
);
