-- Apply once to an existing database before deploying collaboration-enabled app code.
-- Fresh databases receive these objects from database/schema.sql.
CREATE TABLE IF NOT EXISTS users (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 oidc_issuer VARCHAR(500) NOT NULL,
 oidc_subject VARCHAR(255) NOT NULL,
 email VARCHAR(320) NOT NULL,
 display_name VARCHAR(255) NOT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 UNIQUE KEY unique_oidc_identity (oidc_issuer(191), oidc_subject),
 UNIQUE KEY unique_user_email (email)
);

ALTER TABLE projects
 ADD COLUMN owner_user_id BIGINT NULL,
 ADD COLUMN sharing_enabled BOOLEAN NOT NULL DEFAULT TRUE,
 ADD INDEX idx_projects_owner (owner_user_id),
 ADD CONSTRAINT fk_projects_owner_user FOREIGN KEY(owner_user_id) REFERENCES users(id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS project_members (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 project_id BIGINT NOT NULL,
 user_id BIGINT NOT NULL,
 member_role ENUM('owner', 'advisor', 'student', 'viewer') NOT NULL,
 added_by BIGINT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE KEY unique_project_member (project_id, user_id),
 INDEX idx_project_members_user (user_id, project_id),
 FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
 FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
 FOREIGN KEY(added_by) REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS project_invites (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 project_id BIGINT NOT NULL,
 email VARCHAR(320) NOT NULL,
 invite_role ENUM('advisor', 'student', 'viewer') NOT NULL,
 token_hash CHAR(64) NOT NULL UNIQUE,
 invited_by BIGINT NOT NULL,
 expires_at DATETIME NOT NULL,
 accepted_at DATETIME NULL,
 revoked_at DATETIME NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_project_invites_project (project_id, created_at),
 INDEX idx_project_invites_email (email),
 FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
 FOREIGN KEY(invited_by) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS project_comments (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 project_id BIGINT NOT NULL,
 author_id BIGINT NOT NULL,
 target_type ENUM('claim', 'paper', 'dataset', 'recommendation') NOT NULL,
 target_key VARCHAR(500) NOT NULL,
 body TEXT NOT NULL,
 resolved_at DATETIME NULL,
 resolved_by BIGINT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 INDEX idx_project_comments_target (project_id, target_type, target_key, created_at),
 INDEX idx_project_comments_unresolved (project_id, resolved_at, created_at),
 FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
 FOREIGN KEY(author_id) REFERENCES users(id) ON DELETE CASCADE,
 FOREIGN KEY(resolved_by) REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS project_approvals (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 project_id BIGINT NOT NULL,
 target_type ENUM('project', 'claim', 'paper', 'dataset', 'recommendation') NOT NULL,
 target_key VARCHAR(500) NOT NULL DEFAULT '',
 decision ENUM('submitted', 'approved', 'rejected') NOT NULL,
 reason TEXT NOT NULL,
 actor_id BIGINT NOT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_project_approvals_target (project_id, target_type, target_key, created_at),
 FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
 FOREIGN KEY(actor_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS project_activity (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 project_id BIGINT NOT NULL,
 actor_id BIGINT NULL,
 action VARCHAR(80) NOT NULL,
 target_type VARCHAR(40) NULL,
 target_key VARCHAR(500) NULL,
 details JSON NOT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_project_activity_history (project_id, created_at, id),
 FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
 FOREIGN KEY(actor_id) REFERENCES users(id) ON DELETE SET NULL
);
