export type EvidenceVerificationStatus =
  | 'verified'
  | 'partially_supported'
  | 'unsupported'
  | 'unverified';

export type EvidenceReviewDecision = 'accepted' | 'rejected';

export interface EvidenceSource {
  id?: number | string | null;
  title: string;
  authors?: string[];
  year?: number | null;
  doi?: string | null;
  url?: string | null;
  abstract?: string | null;
  source_provider?: string | null;
}

export interface EvidenceRecord {
  id: number;
  source_id: number;
  quoted_text: string;
  page_or_section: string | null;
  claim_type: string;
  confidence: number;
  relevance_score?: number;
  matched_terms?: string[];
  source: EvidenceSource;
  created_at?: string;
  review_decision?: EvidenceReviewDecision | null;
}

export interface ClaimVerification {
  id: number;
  claim_text: string;
  category: string;
  status: EvidenceVerificationStatus;
  confidence: number;
  rationale: string;
  methodology?: Record<string, unknown>;
  evidence: EvidenceRecord[];
  duplicate_citations_removed?: Array<{
    title?: string;
    doi?: string | null;
    url?: string | null;
  }>;
  created_at?: string;
}

export interface EvidenceApiResponse<T> {
  data: T;
  mode: 'mysql' | 'demo';
  duplicate_citation?: boolean;
}

export interface ClaimVerificationRequest {
  claim_text: string;
  category?: string;
  maximum_evidence?: number;
}

export interface EvidenceReviewRequest {
  decision: 'accept' | 'reject';
  reason: string;
}

export interface EvidenceReview {
  id: number;
  evidence_id: number;
  decision: EvidenceReviewDecision;
  reason: string;
  created_at: string;
}

export interface IngestedDocument {
  id: number | string;
  title?: string | null;
  filename: string;
  source_url?: string | null;
  content_type?: string | null;
  authors?: string[];
  year?: number | null;
  doi?: string | null;
  status: 'processing' | 'completed' | 'failed';
  error?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface ProviderStatus {
  semantic_scholar?: string | null;
  openalex?: string | null;
  [provider: string]: string | null | undefined;
}

export interface EvidenceAnalysisFields {
  evidence?: EvidenceRecord[];
  claim_verifications?: ClaimVerification[];
  claims?: Array<{
    id?: number;
    claim_text: string;
    category?: string;
    supporting_evidence_ids?: number[];
    confidence?: number;
    verification_status?: EvidenceVerificationStatus;
  }>;
  recommendations?: Array<{
    id?: number;
    feature: string;
    why?: string;
    supporting_evidence_ids?: number[];
    evidence_status?: 'inferred' | 'partially_verified' | 'evidence_supported';
    confidence?: number;
  }>;
  evaluation?: Record<string, number | null>;
  score_confidence?: Record<string, number | null>;
  supporting_evidence?: Record<string, { supports: number[]; limits: number[] }>;
  missing_evidence?: Record<string, string[]>;
  score_explanation?: Record<string, string>;
  methodology?: Record<string, unknown>;
  api_status?: ProviderStatus;
}
