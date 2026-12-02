import unittest

from services.project_feedback import (
    MAX_REASON_LENGTH,
    prepare_feedback,
    rank_items,
)


class ProjectFeedbackTests(unittest.TestCase):
    def test_acceptance_reorders_without_removing_or_mutating_paper_evidence(self):
        accepted = {
            'title': 'Crop disease images from field studies',
            'doi': '10.1234/field-study',
            'similarity_score': 77,
            'supporting_evidence_ids': [12, 19],
            'source_papers': [{'title': 'Source record'}],
        }
        other = {
            'title': 'Crop disease image classification',
            'doi': '10.1234/other-study',
            'similarity_score': 80,
            'supporting_evidence_ids': [24],
        }
        before = [dict(accepted), dict(other)]
        feedback = prepare_feedback('paper', accepted, 'accepted', 'Relevant field setting.')
        preferences = [{
            'item_key': feedback['item_key'],
            'item_title': feedback['item_title'],
            'decision': feedback['decision'],
            'preference_terms': feedback['preference_terms'],
        }]

        ranked = rank_items([other, accepted], 'paper', preferences)

        self.assertEqual(len(ranked), 2)
        self.assertEqual(ranked[0]['doi'], '10.1234/field-study')
        self.assertEqual(ranked[0]['supporting_evidence_ids'], [12, 19])
        self.assertEqual(ranked[0]['feedback_ranking']['current_decision'], 'accepted')
        self.assertEqual(ranked[0]['feedback_ranking']['position'], 1)
        self.assertIn('previously accepted', ranked[0]['feedback_ranking']['explanation'])
        self.assertEqual([accepted, other], before)

    def test_rejection_changes_rank_but_keeps_dataset_available(self):
        dataset = {
            'id': 'org/crop-images',
            'title': 'Crop images',
            'similarity_score': 83,
            'license': 'unknown',
            'metadata_warnings': ['License information unavailable.'],
        }
        feedback = prepare_feedback('dataset', dataset, 'rejected')
        ranked = rank_items(
            [dataset],
            'dataset',
            [{
                'item_key': feedback['item_key'],
                'item_title': feedback['item_title'],
                'decision': feedback['decision'],
                'preference_terms': feedback['preference_terms'],
            }],
        )

        self.assertEqual(len(ranked), 1)
        self.assertEqual(ranked[0]['license'], 'unknown')
        self.assertEqual(ranked[0]['metadata_warnings'], ['License information unavailable.'])
        self.assertEqual(ranked[0]['feedback_ranking']['adjustment'], -5)
        self.assertEqual(ranked[0]['feedback_ranking']['current_decision'], 'rejected')

    def test_innovation_feedback_keeps_evidence_identifiers_and_reason(self):
        innovation = {
            'feature': 'Expand field dataset validation',
            'problem': 'Limited field coverage',
            'supporting_evidence_ids': [4, 9],
            'evidence_status': 'partially_verified',
            'confidence': 0.4,
        }
        feedback = prepare_feedback(
            'innovation',
            innovation,
            'accepted',
            'The linked field-study limitation applies.',
        )

        self.assertEqual(feedback['item_title'], innovation['feature'])
        self.assertEqual(feedback['item_snapshot']['supporting_evidence_ids'], [4, 9])
        self.assertEqual(feedback['reason'], 'The linked field-study limitation applies.')

    def test_innovations_keep_their_original_order_without_matching_feedback(self):
        recommendations = [
            {'feature': 'First evidence-backed recommendation', 'confidence': 0.2, 'supporting_evidence_ids': [1]},
            {'feature': 'Second evidence-backed recommendation', 'confidence': 0.9, 'supporting_evidence_ids': [2]},
        ]

        ranked = rank_items(recommendations, 'innovation', [])

        self.assertEqual(
            [item['feature'] for item in ranked],
            [item['feature'] for item in recommendations],
        )
        self.assertEqual(ranked[0]['supporting_evidence_ids'], [1])
        self.assertEqual(ranked[0]['feedback_ranking']['adjustment'], 0)

    def test_feedback_validation_and_http_url_filtering(self):
        item = {
            'title': 'A paper title',
            'url': 'javascript:alert(1)',
            'doi': '10.1234/example',
        }
        feedback = prepare_feedback('paper', item, 'accepted')
        self.assertIsNone(feedback['source_url'])
        self.assertIsNone(feedback['item_snapshot']['url'])
        with self.assertRaises(ValueError):
            prepare_feedback('book', item, 'accepted')
        with self.assertRaises(ValueError):
            prepare_feedback('paper', item, 'ignored')
        with self.assertRaises(ValueError):
            prepare_feedback('paper', item, 'accepted', 'x' * (MAX_REASON_LENGTH + 1))
        with self.assertRaises(ValueError):
            rank_items([item, None], 'paper', [])


if __name__ == '__main__':
    unittest.main()
