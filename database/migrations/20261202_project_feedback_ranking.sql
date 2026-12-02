CREATE TABLE IF NOT EXISTS project_feedback_history (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 project_id BIGINT NOT NULL,
 user_id BIGINT NOT NULL,
 item_type ENUM('paper', 'dataset', 'innovation') NOT NULL,
 item_key CHAR(64) NOT NULL,
 item_title VARCHAR(500) NOT NULL,
 source_url TEXT NULL,
 item_snapshot JSON NOT NULL,
 decision ENUM('accepted', 'rejected') NOT NULL,
 reason TEXT NOT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_project_feedback_history (project_id, user_id, created_at, id),
 INDEX idx_user_feedback_history (user_id, created_at),
 INDEX idx_project_feedback_item (project_id, item_type, item_key),
 FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
 FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS project_feedback_preferences (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 user_id BIGINT NOT NULL,
 item_type ENUM('paper', 'dataset', 'innovation') NOT NULL,
 item_key CHAR(64) NOT NULL,
 item_title VARCHAR(500) NOT NULL,
 decision ENUM('accepted', 'rejected') NOT NULL,
 preference_terms JSON NOT NULL,
 updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 UNIQUE KEY unique_user_feedback_preference (user_id, item_type, item_key),
 INDEX idx_project_feedback_preferences (user_id, item_type),
 FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);
