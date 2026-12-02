CREATE DATABASE IF NOT EXISTS student_research CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE student_research;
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
CREATE TABLE IF NOT EXISTS projects (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, title VARCHAR(500) NOT NULL, description TEXT NOT NULL,
 domain VARCHAR(120), technologies JSON, project_level VARCHAR(80), created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
 owner_user_id BIGINT NULL, sharing_enabled BOOLEAN NOT NULL DEFAULT TRUE,
 INDEX idx_projects_owner (owner_user_id),
 FOREIGN KEY(owner_user_id) REFERENCES users(id) ON DELETE SET NULL
);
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
CREATE TABLE IF NOT EXISTS project_analysis_snapshots (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 project_id BIGINT NOT NULL,
 version INT NOT NULL,
 mode ENUM('live', 'demo') NOT NULL,
 snapshot_data JSON NOT NULL,
 source_status JSON NOT NULL,
 dataset_status JSON NOT NULL,
 archived BOOLEAN NOT NULL DEFAULT FALSE,
 created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
 UNIQUE KEY unique_project_snapshot_version (project_id, version),
 INDEX idx_project_snapshots_created (project_id, created_at),
 FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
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
CREATE TABLE IF NOT EXISTS project_experiment_plans (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 project_id BIGINT NOT NULL,
 plan_data JSON NOT NULL,
 created_by BIGINT NULL,
 updated_by BIGINT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 INDEX idx_experiment_plans_project_updated (project_id, updated_at, id),
 FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
 FOREIGN KEY(created_by) REFERENCES users(id) ON DELETE SET NULL,
 FOREIGN KEY(updated_by) REFERENCES users(id) ON DELETE SET NULL
);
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
CREATE TABLE IF NOT EXISTS project_alert_subscriptions (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 project_id BIGINT NOT NULL,
 user_id BIGINT NOT NULL,
 query_text VARCHAR(500) NOT NULL,
 source_type ENUM('papers', 'datasets', 'patents', 'research_gaps') NOT NULL,
 source_provider VARCHAR(255) NOT NULL,
 search_period_hours SMALLINT UNSIGNED NOT NULL DEFAULT 24,
 delivery_channel ENUM('in_app', 'email') NOT NULL DEFAULT 'in_app',
 status ENUM('active', 'paused') NOT NULL DEFAULT 'active',
 next_run_at DATETIME NULL,
 last_checked_at DATETIME NULL,
 last_search_status JSON NULL,
 last_error TEXT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 INDEX idx_project_alerts_due (status, next_run_at, id),
 INDEX idx_project_alerts_user (project_id, user_id, created_at),
 FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
 FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
 CHECK (search_period_hours BETWEEN 1 AND 720)
);
CREATE TABLE IF NOT EXISTS project_alert_notifications (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 alert_id BIGINT NOT NULL,
 project_id BIGINT NOT NULL,
 user_id BIGINT NOT NULL,
 dedupe_key CHAR(64) NOT NULL,
 source_type VARCHAR(40) NOT NULL,
 source_provider VARCHAR(255) NOT NULL,
 external_id VARCHAR(1000) NOT NULL,
 title VARCHAR(1000) NOT NULL,
 source_url TEXT NULL,
 summary TEXT NULL,
 published_at VARCHAR(120) NULL,
 payload JSON NOT NULL,
 delivery_channel ENUM('in_app', 'email') NOT NULL,
 delivery_status ENUM('pending', 'sending', 'delivered', 'sent', 'failed') NOT NULL,
 delivery_error TEXT NULL,
 attempt_count TINYINT UNSIGNED NOT NULL DEFAULT 0,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 delivered_at DATETIME NULL,
 read_at DATETIME NULL,
 UNIQUE KEY unique_alert_notification (alert_id, dedupe_key),
 INDEX idx_alert_notifications_inbox (project_id, user_id, created_at, id),
 INDEX idx_alert_notifications_delivery (delivery_status, attempt_count, created_at),
 FOREIGN KEY(alert_id) REFERENCES project_alert_subscriptions(id) ON DELETE CASCADE,
 FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
 FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS research_papers (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, title TEXT NOT NULL, abstract LONGTEXT, authors JSON, year INT,
 domain VARCHAR(120), keywords JSON, methodology TEXT, dataset TEXT, limitations TEXT,
 doi VARCHAR(255), url TEXT, source VARCHAR(80), created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
 UNIQUE KEY unique_doi (doi)
);
CREATE TABLE IF NOT EXISTS project_comparisons (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, project_id BIGINT NOT NULL, paper_id BIGINT NOT NULL,
 similarity_score FLOAT, method_similarity FLOAT, dataset_similarity FLOAT, technology_similarity FLOAT,
 created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
 FOREIGN KEY(paper_id) REFERENCES research_papers(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS evaluations (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, project_id BIGINT NOT NULL, novelty_score INT,
 innovation_score INT, feasibility_score INT, research_potential_score INT, impact_score INT,
 recommendations JSON, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS project_recommendations (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 project_id BIGINT NULL,
 recommendation_fingerprint CHAR(64) NOT NULL,
 feature VARCHAR(500) NOT NULL,
 explanation TEXT NOT NULL,
 problem TEXT NOT NULL,
 difficulty VARCHAR(40) NOT NULL,
 resources JSON NOT NULL,
 source_papers JSON NOT NULL,
 supporting_evidence_ids JSON NOT NULL,
 evidence_status ENUM('inferred', 'partially_verified', 'evidence_supported') NOT NULL,
 confidence DECIMAL(5,4) NOT NULL,
 confidence_methodology TEXT NOT NULL,
 rationale TEXT NOT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE KEY unique_project_recommendation (project_id, recommendation_fingerprint),
 INDEX idx_project_recommendations_created (project_id, created_at),
 FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE SET NULL,
 CHECK (confidence >= 0 AND confidence <= 1)
);
CREATE TABLE IF NOT EXISTS recommendation_decisions (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 recommendation_id BIGINT NOT NULL,
 decision ENUM('accepted', 'rejected') NOT NULL,
 reason TEXT NOT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_recommendation_decisions_history (recommendation_id, created_at),
 FOREIGN KEY(recommendation_id) REFERENCES project_recommendations(id) ON DELETE CASCADE
);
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

CREATE TABLE IF NOT EXISTS project_snapshots (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 project_id BIGINT NULL,
 project_data JSON NOT NULL,
 analysis_data JSON NOT NULL,
 version VARCHAR(64) NOT NULL DEFAULT '1',
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_project_snapshots_project_created (project_id, created_at),
 FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS evidence_sources (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 title TEXT NOT NULL,
 authors JSON NOT NULL,
 year INT NULL,
 doi VARCHAR(255) NULL,
 url TEXT NULL,
 abstract LONGTEXT NULL,
 source_provider VARCHAR(80) NOT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_evidence_sources_doi (doi)
);
CREATE TABLE IF NOT EXISTS evidence_records (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 source_id BIGINT NOT NULL,
 quoted_text LONGTEXT NOT NULL,
 page_or_section VARCHAR(500) NOT NULL,
 claim_type VARCHAR(120) NOT NULL,
 confidence DECIMAL(5,4) NOT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_evidence_records_source_created (source_id, created_at),
 FOREIGN KEY(source_id) REFERENCES evidence_sources(id) ON DELETE CASCADE,
 CHECK (confidence >= 0 AND confidence <= 1)
);
CREATE TABLE IF NOT EXISTS claim_verifications (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 claim_text TEXT NOT NULL,
 category VARCHAR(120) NOT NULL,
 verification_status ENUM('verified', 'partially_supported', 'unsupported') NOT NULL,
 confidence DECIMAL(5,4) NOT NULL,
 rationale TEXT NOT NULL,
 methodology JSON NOT NULL,
 duplicate_citations_removed JSON NOT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_claim_verifications_created (created_at),
 CHECK (confidence >= 0 AND confidence <= 1)
);
CREATE TABLE IF NOT EXISTS verification_evidence (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 verification_id BIGINT NOT NULL,
 evidence_id BIGINT NOT NULL,
 relevance_score DECIMAL(5,4) NOT NULL,
 matched_terms JSON NOT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE KEY unique_verification_evidence (verification_id, evidence_id),
 FOREIGN KEY(verification_id) REFERENCES claim_verifications(id) ON DELETE CASCADE,
 FOREIGN KEY(evidence_id) REFERENCES evidence_records(id) ON DELETE CASCADE,
 CHECK (relevance_score >= 0 AND relevance_score <= 1)
);
CREATE TABLE IF NOT EXISTS evidence_reviews (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 evidence_id BIGINT NOT NULL,
 decision ENUM('accepted', 'rejected') NOT NULL,
 reason TEXT NOT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_evidence_reviews_history (evidence_id, created_at),
 FOREIGN KEY(evidence_id) REFERENCES evidence_records(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS analysis_claims (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 snapshot_id BIGINT NOT NULL,
 claim_text TEXT NOT NULL,
 category VARCHAR(120) NOT NULL,
 supporting_evidence_ids JSON NOT NULL,
 confidence DECIMAL(5,4) NOT NULL,
 verification_status ENUM('unverified', 'verified', 'partially_supported', 'unsupported', 'rejected')
   NOT NULL DEFAULT 'unverified',
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_analysis_claims_snapshot (snapshot_id),
 FOREIGN KEY(snapshot_id) REFERENCES project_snapshots(id) ON DELETE CASCADE,
 CHECK (confidence >= 0 AND confidence <= 1)
);

CREATE TABLE IF NOT EXISTS ingested_documents (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 title VARCHAR(1000) NULL,
 filename VARCHAR(255) NOT NULL,
 source_url TEXT NULL,
 content_type VARCHAR(120) NULL,
 authors JSON NULL,
 year INT NULL,
 doi VARCHAR(255) NULL,
 abstract TEXT NULL,
 full_text LONGTEXT NULL,
 status ENUM('processing', 'completed', 'failed') NOT NULL DEFAULT 'processing',
 error_message TEXT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 FULLTEXT KEY ft_ingested_documents_full_text (full_text),
 INDEX idx_ingested_documents_status_created (status, created_at)
);
CREATE TABLE IF NOT EXISTS document_sections (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 document_id BIGINT NOT NULL,
 section_title VARCHAR(500) NOT NULL,
 page_number INT NULL,
 content LONGTEXT NOT NULL,
 FULLTEXT KEY ft_document_sections_content (content),
 INDEX idx_document_sections_document_page (document_id, page_number),
 FOREIGN KEY(document_id) REFERENCES ingested_documents(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS paper_reviews (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 document_id BIGINT NULL,
 title VARCHAR(1000) NOT NULL,
 source_type ENUM('abstract', 'full_text') NOT NULL,
 content_hash CHAR(64) NOT NULL,
 review_data JSON NOT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_paper_reviews_document_created (document_id, created_at),
 FOREIGN KEY(document_id) REFERENCES ingested_documents(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS research_gap_reviews (
 id BIGINT AUTO_INCREMENT PRIMARY KEY,
 snapshot_id BIGINT NOT NULL,
 gap_id VARCHAR(64) NOT NULL,
 decision ENUM('confirmed', 'rejected') NOT NULL,
 reason TEXT NOT NULL,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_research_gap_reviews_history (snapshot_id, gap_id, created_at, id),
 FOREIGN KEY(snapshot_id) REFERENCES project_analysis_snapshots(id) ON DELETE CASCADE
);
