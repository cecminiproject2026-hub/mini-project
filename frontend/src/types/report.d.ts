export interface ReportSource {
  title: string;
  authors?: Array<string | { given?: string; family?: string }>;
  year?: number | string | null;
  doi?: string | null;
  url?: string | null;
  abstract?: string | null;
  source_provider?: string | null;
  similarity_score?: number | null;
}

export interface ReportEvidence {
  id?: number | string;
  quoted_text: string;
  page_or_section?: string | null;
  claim_type?: string | null;
  confidence?: number | null;
  review_decision?: 'accepted' | 'rejected' | null;
  source?: ReportSource;
}

export interface ReportClaim {
  id?: number | string;
  claim_text: string;
  category?: string;
  verification_status?: 'verified' | 'partially_supported' | 'unsupported' | 'rejected' | 'unverified';
  confidence?: number;
  rationale?: string;
  supporting_evidence_ids?: number[];
}

export interface ProjectReport {
  project: {
    id?: number;
    title: string;
    description: string;
    domain?: string | null;
    project_level?: string | null;
    technologies: string[];
  };
  snapshot: {
    id?: number;
    project_id?: number;
    version?: number;
    mode?: 'demo' | 'live' | string;
    created_at?: string | null;
    source_status: Record<string, unknown>;
    dataset_status: Record<string, unknown> | string;
  };
  executive_summary: string;
  sources: ReportSource[];
  evidence: ReportEvidence[];
  claims: {
    verified: ReportClaim[];
    rejected: ReportClaim[];
    other: ReportClaim[];
    rejected_evidence: ReportEvidence[];
  };
  methodology: Record<string, unknown>;
  confidence: {
    scores: Record<string, number>;
    claims: Record<string, number>;
    recommendations: Array<Record<string, unknown>>;
  };
  evaluation: {
    scores: Record<string, number | null>;
    explanations: Record<string, string>;
    supporting_evidence: Record<string, unknown>;
    missing_evidence: Record<string, unknown>;
  };
  datasets: {
    status: Record<string, unknown> | string;
    results: Array<Record<string, unknown>>;
  };
  innovation_recommendations: Array<Record<string, unknown>>;
  limitations: Array<Record<string, unknown>>;
  research_gaps: Array<Record<string, unknown>>;
  provider_status: Record<string, unknown>;
  notice: string;
}

export interface ReportPreviewResponse {
  data: ProjectReport;
  export_allowed: boolean;
  missing_evidence: string[];
  mode: 'demo' | 'mysql';
}
