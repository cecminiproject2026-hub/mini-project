import json


_TEXT_FIELDS = {
    'baselines': ('method', 'rationale'),
    'datasets': ('name', 'purpose'),
    'metrics': ('name', 'target'),
    'phases': ('name', 'activities'),
    'resources': ('name', 'quantity'),
    'success_criteria': ('criterion', 'threshold'),
    'risks': ('kind', 'description', 'mitigation'),
    'milestones': ('name', 'phase', 'assigned_to', 'due_date'),
    'recommendation_links': ('recommendation_id', 'feature'),
}


def _validate_text(value, field, max_length=4000):
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        return None, f'{field} must be a non-empty string of at most {max_length} characters'
    return value.strip(), None


def _validate_evidence_ids(value, field):
    if not isinstance(value, list) or len(value) > 200:
        return None, f'{field} must be an array of at most 200 positive integer evidence IDs'
    if any(type(item) is not int or item < 1 for item in value):
        return None, f'{field} must contain only positive integer evidence IDs'
    return list(dict.fromkeys(value)), None


def validate_experiment_plan(value):
    if not isinstance(value, dict):
        return None, 'plan must be an object'

    title, error = _validate_text(value.get('title'), 'plan.title', 200)
    if error:
        return None, error
    overview, error = _validate_text(value.get('overview'), 'plan.overview')
    if error:
        return None, error
    evidence_ids, error = _validate_evidence_ids(value.get('evidence_ids', []), 'plan.evidence_ids')
    if error:
        return None, error

    plan = {
        'schema_version': 1,
        'title': title,
        'overview': overview,
        'evidence_ids': evidence_ids,
    }

    for section, fields in _TEXT_FIELDS.items():
        items = value.get(section, [])
        if not isinstance(items, list) or len(items) > 100:
            return None, f'plan.{section} must be an array of at most 100 items'
        validated_items = []
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                return None, f'plan.{section}[{index}] must be an object'
            validated = {}
            for field in fields:
                field_value = item.get(field, '')
                if field == 'recommendation_id':
                    if not isinstance(field_value, (int, str)) or not str(field_value).strip() or len(str(field_value)) > 100:
                        return None, f'plan.{section}[{index}].{field} must be a non-empty identifier'
                    validated[field] = str(field_value).strip()
                else:
                    text, error = _validate_text(
                        field_value,
                        f'plan.{section}[{index}].{field}',
                        2000,
                    )
                    if error:
                        return None, error
                    validated[field] = text
            item_evidence, error = _validate_evidence_ids(
                item.get('evidence_ids', []),
                f'plan.{section}[{index}].evidence_ids',
            )
            if error:
                return None, error
            validated['evidence_ids'] = item_evidence
            validated_items.append(validated)
        plan[section] = validated_items

    effort = value.get('estimated_effort')
    if not isinstance(effort, dict):
        return None, 'plan.estimated_effort must be an object'
    for field in ('person_days', 'duration_weeks'):
        amount = effort.get(field)
        if type(amount) not in (int, float) or amount < 0 or amount > 100000:
            return None, f'plan.estimated_effort.{field} must be a number from 0 to 100000'
    plan['estimated_effort'] = {
        'person_days': effort['person_days'],
        'duration_weeks': effort['duration_weeks'],
    }
    return plan, None


def decode_plan_data(value):
    return json.loads(value) if isinstance(value, str) else value


def render_experiment_plan_markdown(plan, project_id, plan_id=None):
    lines = [
        f"# {plan['title']}",
        '',
        plan['overview'],
        '',
        f"- Project ID: {project_id}",
    ]
    if plan_id is not None:
        lines.append(f'- Experiment plan ID: {plan_id}')
    lines.extend([
        f"- Estimated effort: {plan['estimated_effort']['person_days']} person-days "
        f"over {plan['estimated_effort']['duration_weeks']} weeks",
        f"- Plan evidence IDs: {', '.join(map(str, plan['evidence_ids'])) or 'None recorded'}",
        '',
    ])
    section_labels = [
        ('baselines', 'Baseline models and methods', ('method', 'rationale')),
        ('datasets', 'Required datasets', ('name', 'purpose')),
        ('metrics', 'Evaluation metrics', ('name', 'target')),
        ('phases', 'Training and testing phases', ('name', 'activities')),
        ('resources', 'Resource requirements', ('name', 'quantity')),
        ('success_criteria', 'Success criteria', ('criterion', 'threshold')),
        ('risks', 'Risks and dependencies', ('kind', 'description', 'mitigation')),
        ('milestones', 'Milestones and assignments', ('name', 'phase', 'assigned_to', 'due_date')),
        ('recommendation_links', 'Innovation recommendations', ('feature', 'recommendation_id')),
    ]
    for key, label, fields in section_labels:
        lines.extend([f'## {label}', ''])
        if not plan[key]:
            lines.extend(['- None specified', ''])
            continue
        for item in plan[key]:
            summary = ' — '.join(item[field] for field in fields if item.get(field))
            evidence = ', '.join(map(str, item['evidence_ids'])) or 'None recorded'
            lines.append(f'- {summary} (evidence IDs: {evidence})')
        lines.append('')
    return '\n'.join(lines)
