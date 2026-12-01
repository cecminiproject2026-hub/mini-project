CREATE DATABASE IF NOT EXISTS student_research CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE student_research;
CREATE TABLE IF NOT EXISTS projects (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, title VARCHAR(500) NOT NULL, description TEXT NOT NULL,
 domain VARCHAR(120), technologies JSON, project_level VARCHAR(80), created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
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
