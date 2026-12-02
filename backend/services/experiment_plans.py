import json
import re
from datetime import date, timedelta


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
_ROADMAP_STAGES = (
    {
        'key': 'literature_review',
        'id': 'literature-review',
        'title': 'Literature review',
        'description': 'Search, screen, and synthesize relevant literature; document the search strategy and open questions.',
        'weight': 14,
        'dependencies': [],
        'risks': [{
            'title': 'Relevant work may be missed',
            'description': 'Terminology or database coverage may leave important work out.',
            'mitigation': 'Search synonyms across more than one source and record inclusion criteria.',
        }],
        'technology_stage': False,
    },
    {
        'key': 'dataset_validation',
        'id': 'dataset-collection-validation',
        'title': 'Dataset collection and validation',
        'description': 'Collect or confirm data access; validate provenance, licensing, quality, and leakage-safe splits.',
        'weight': 16,
        'dependencies': ['literature-review'],
        'risks': [{
            'title': 'Data access or quality gap',
            'description': 'Access, license, imbalance, or data quality may block the planned evaluation.',
            'mitigation': 'Verify access and license early; define a documented fallback dataset.',
        }],
        'technology_stage': False,
    },
    {
        'key': 'baseline_implementation',
        'id': 'baseline-implementation',
        'title': 'Baseline implementation',
        'description': 'Build a simple, reproducible baseline and capture its configuration, data split, and initial metrics.',
        'weight': 14,
        'dependencies': ['dataset-collection-validation'],
        'risks': [{
            'title': 'Baseline is not comparable',
            'description': 'Different data processing or evaluation settings can make comparisons misleading.',
            'mitigation': 'Fix shared preprocessing, splits, and metrics before comparing methods.',
        }],
        'technology_stage': True,
    },
    {
        'key': 'main_implementation',
        'id': 'main-implementation',
        'title': 'Main implementation',
        'description': 'Implement the proposed system in small increments and integrate the submitted technology stack.',
        'weight': 22,
        'dependencies': ['baseline-implementation'],
        'risks': [{
            'title': 'Integration or scope growth',
            'description': 'Multiple tools or features can exceed the available project time.',
            'mitigation': 'Freeze a minimum viable scope and integrate one component at a time.',
        }],
        'technology_stage': True,
    },
    {
        'key': 'evaluation',
        'id': 'evaluation',
        'title': 'Evaluation',
        'description': 'Run the pre-defined evaluation against the baseline; report metrics, errors, and limitations.',
        'weight': 14,
        'dependencies': ['main-implementation'],
        'risks': [{
            'title': 'Biased or irreproducible result',
            'description': 'Leakage, one-off runs, or post-hoc metric changes can inflate results.',
            'mitigation': 'Keep the test set untouched, log seeds/configurations, and report repeated-run variation.',
        }],
        'technology_stage': True,
    },
    {
        'key': 'report',
        'id': 'report-writing',
        'title': 'Report writing',
        'description': 'Write the report with verified citations, methods, results, limitations, and reproducibility details.',
        'weight': 12,
        'dependencies': ['evaluation'],
        'risks': [{
            'title': 'Evidence and deliverables are incomplete',
            'description': 'Late writing can leave results, citations, or limitations unverified.',
            'mitigation': 'Maintain notes and citations throughout implementation; reserve review time.',
        }],
        'technology_stage': False,
    },
    {
        'key': 'presentation',
        'id': 'presentation',
        'title': 'Presentation and final handoff',
        'description': 'Prepare and rehearse the presentation, verify the live or recorded demo, and hand off code and data notes.',
        'weight': 8,
        'dependencies': ['report-writing'],
        'risks': [{
            'title': 'Demo or handoff failure',
            'description': 'Network, device, or setup issues may prevent a live demonstration.',
            'mitigation': 'Rehearse on the target setup and keep a short offline recording as a fallback.',
        }],
        'technology_stage': True,
    },
)
_ROADMAP_KEYS = {stage['key'] for stage in _ROADMAP_STAGES}
_ROADMAP_STATUSES = {'not_started', 'in_progress', 'blocked', 'completed'}
_PROJECT_LEVELS = {
    'mini project': (8, 24),
    'major project': (16, 56),
    'research project': (24, 84),
    'final year project': (20, 70),
    'master / capstone thesis': (32, 112),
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


def _validate_roadmap(value):
    if not isinstance(value, dict):
        return None, 'plan.roadmap must be an object'
    level, error = _validate_text(value.get('project_level'), 'plan.roadmap.project_level', 80)
    if error:
        return None, error
    technologies = value.get('technologies', [])
    if (
        not isinstance(technologies, list) or len(technologies) > 100 or
        any(not isinstance(item, str) or not item.strip() or len(item) > 120 for item in technologies)
    ):
        return None, 'plan.roadmap.technologies must contain up to 100 non-empty strings'
    try:
        schedule_start = date.fromisoformat(value.get('schedule_start', ''))
    except (TypeError, ValueError):
        return None, 'plan.roadmap.schedule_start must be an ISO date'
    duration = value.get('total_duration_weeks')
    effort = value.get('total_effort_days')
    if type(duration) is not int or not 1 <= duration <= 104:
        return None, 'plan.roadmap.total_duration_weeks must be an integer from 1 to 104'
    if isinstance(effort, bool) or not isinstance(effort, (int, float)) or not 0 <= effort <= 100000:
        return None, 'plan.roadmap.total_effort_days must be a number from 0 to 100000'
    notes = value.get('adjustment_notes', [])
    if (
        not isinstance(notes, list) or len(notes) > 20 or
        any(not isinstance(item, str) or len(item) > 500 for item in notes)
    ):
        return None, 'plan.roadmap.adjustment_notes must be a list of short strings'
    items = value.get('milestones')
    if not isinstance(items, list) or len(items) > 50:
        return None, 'plan.roadmap.milestones must be an array of at most 50 items'

    milestones = []
    seen_ids = set()
    seen_keys = set()
    for index, item in enumerate(items):
        field = f'plan.roadmap.milestones[{index}]'
        if not isinstance(item, dict):
            return None, f'{field} must be an object'
        milestone_id = item.get('id')
        if not isinstance(milestone_id, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,79}', milestone_id):
            return None, f'{field}.id is invalid'
        if milestone_id in seen_ids:
            return None, f'{field}.id must be unique'
        seen_ids.add(milestone_id)
        key = item.get('key')
        if not isinstance(key, str) or key not in _ROADMAP_KEYS or key in seen_keys:
            return None, f'{field}.key must be a unique supported milestone type'
        seen_keys.add(key)

        validated = {'id': milestone_id, 'key': key}
        for field_name, max_length in (
            ('title', 200), ('description', 2000), ('owner', 200),
        ):
            text, error = _validate_text(item.get(field_name), f'{field}.{field_name}', max_length)
            if error:
                return None, error
            validated[field_name] = text
        for field_name in ('start_date', 'due_date'):
            try:
                validated[field_name] = date.fromisoformat(item.get(field_name, '')).isoformat()
            except (TypeError, ValueError):
                return None, f'{field}.{field_name} must be an ISO date'
        if validated['due_date'] < validated['start_date']:
            return None, f'{field}.due_date must not be before start_date'
        effort_days = item.get('effort_days')
        if (
            isinstance(effort_days, bool) or not isinstance(effort_days, (int, float))
            or not 0 <= effort_days <= 100000
        ):
            return None, f'{field}.effort_days must be a number from 0 to 100000'
        validated['effort_days'] = effort_days
        status = item.get('status')
        if not isinstance(status, str) or status not in _ROADMAP_STATUSES:
            return None, f'{field}.status is invalid'
        validated['status'] = status

        dependencies = item.get('depends_on', [])
        if (
            not isinstance(dependencies, list) or len(dependencies) > 50 or
            any(not isinstance(dep, str) for dep in dependencies) or
            len(set(dependencies)) != len(dependencies) or milestone_id in dependencies
        ):
            return None, f'{field}.depends_on must contain unique milestone IDs'
        validated['depends_on'] = dependencies
        milestone_technologies = item.get('technologies', [])
        if (
            not isinstance(milestone_technologies, list) or len(milestone_technologies) > 100 or
            any(not isinstance(tech, str) or not tech.strip() or len(tech) > 120 for tech in milestone_technologies)
        ):
            return None, f'{field}.technologies must be a list of non-empty strings'
        validated['technologies'] = list(dict.fromkeys(tech.strip() for tech in milestone_technologies))

        risks = item.get('risks', [])
        if not isinstance(risks, list) or len(risks) > 20:
            return None, f'{field}.risks must be a list of at most 20 risks'
        validated_risks = []
        for risk_index, risk in enumerate(risks):
            if not isinstance(risk, dict):
                return None, f'{field}.risks[{risk_index}] must be an object'
            validated_risk = {}
            for risk_field in ('title', 'description', 'mitigation'):
                text, error = _validate_text(
                    risk.get(risk_field),
                    f'{field}.risks[{risk_index}].{risk_field}',
                    1000,
                )
                if error:
                    return None, error
                validated_risk[risk_field] = text
            validated_risks.append(validated_risk)
        validated['risks'] = validated_risks

        recommendations = item.get('recommendations', [])
        if not isinstance(recommendations, list) or len(recommendations) > 50:
            return None, f'{field}.recommendations must be a list of at most 50 items'
        validated_recommendations = []
        for rec_index, recommendation in enumerate(recommendations):
            if not isinstance(recommendation, dict):
                return None, f'{field}.recommendations[{rec_index}] must be an object'
            raw_recommendation_id = recommendation.get('id')
            if isinstance(raw_recommendation_id, bool) or not isinstance(raw_recommendation_id, (int, str)):
                return None, f'{field}.recommendations[{rec_index}].id must be a string or integer'
            recommendation_id, error = _validate_text(
                str(raw_recommendation_id),
                f'{field}.recommendations[{rec_index}].id',
                100,
            )
            if error:
                return None, error
            feature, error = _validate_text(
                recommendation.get('feature'),
                f'{field}.recommendations[{rec_index}].feature',
                500,
            )
            if error:
                return None, error
            evidence_ids, error = _validate_evidence_ids(
                recommendation.get('evidence_ids', []),
                f'{field}.recommendations[{rec_index}].evidence_ids',
            )
            if error:
                return None, error
            validated_recommendations.append({
                'id': recommendation_id,
                'feature': feature,
                'evidence_ids': evidence_ids,
            })
        validated['recommendations'] = validated_recommendations
        milestones.append(validated)

    if seen_keys != _ROADMAP_KEYS:
        return None, 'plan.roadmap.milestones must include all required roadmap stages'
    id_set = {milestone['id'] for milestone in milestones}
    if any(dep not in id_set for milestone in milestones for dep in milestone['depends_on']):
        return None, 'plan.roadmap dependencies must reference existing milestone IDs'
    by_id = {milestone['id']: milestone for milestone in milestones}
    visiting = set()
    visited = set()

    def has_cycle(milestone_id):
        if milestone_id in visiting:
            return True
        if milestone_id in visited:
            return False
        visiting.add(milestone_id)
        if any(has_cycle(dep) for dep in by_id[milestone_id]['depends_on']):
            return True
        visiting.remove(milestone_id)
        visited.add(milestone_id)
        return False

    if any(has_cycle(milestone['id']) for milestone in milestones):
        return None, 'plan.roadmap dependencies must not contain cycles'

    return {
        'project_level': level,
        'technologies': list(dict.fromkeys(technology.strip() for technology in technologies)),
        'schedule_start': schedule_start.isoformat(),
        'total_duration_weeks': duration,
        'total_effort_days': effort,
        'adjustment_notes': [note.strip() for note in notes],
        'milestones': milestones,
    }, None


def _requires_hardware_validation(technologies):
    hardware_technologies = {
        'esp32', 'arduino', 'jetson', 'ros', 'ros2', 'hardware', 'iot',
    }
    for technology in technologies:
        tokens = re.findall(r'[a-z0-9]+', technology.casefold())
        normalized = re.sub(r'[^a-z0-9]+', '', technology.casefold())
        if (
            hardware_technologies.intersection(tokens)
            or {'raspberry', 'pi'}.issubset(tokens)
            or normalized.startswith(('raspberrypi', 'jetson'))
        ):
            return True
    return False


def build_milestone_roadmap(project, recommendations=None, start_date=None):
    level = (project.get('project_level') or 'Major Project').strip()
    technologies = list(dict.fromkeys(
        item.strip() for item in (project.get('technologies') or [])
        if isinstance(item, str) and item.strip()
    ))
    level_weeks, base_effort = _PROJECT_LEVELS.get(
        level.casefold(), _PROJECT_LEVELS['major project']
    )
    technology_adjustment_weeks = min(4, max(0, (len(technologies) - 3 + 1) // 2))
    duration_weeks = level_weeks + technology_adjustment_weeks
    effort_days = round(base_effort * (1 + 0.1 * technology_adjustment_weeks), 1)
    schedule_start = start_date or date.today()
    recommendations = recommendations or []
    normalized_recommendations = [
        {
            'id': str(item.get('id') or item.get('feature') or f'recommendation-{index + 1}'),
            'feature': item.get('feature', 'Innovation recommendation').strip(),
            'evidence_ids': item.get('supporting_evidence_ids', item.get('evidence_ids', [])),
        }
        for index, item in enumerate(recommendations)
        if isinstance(item, dict) and isinstance(item.get('feature'), str) and item.get('feature').strip()
    ][:50]
    weights_total = sum(stage['weight'] for stage in _ROADMAP_STAGES)
    total_days = duration_weeks * 7
    stage_efforts = [
        round(effort_days * stage['weight'] / weights_total, 1)
        for stage in _ROADMAP_STAGES
    ]
    stage_efforts[-1] = round(effort_days - sum(stage_efforts[:-1]), 1)
    milestones = []
    elapsed_weight = 0
    technology_risk = _requires_hardware_validation(technologies)
    for stage_index, stage in enumerate(_ROADMAP_STAGES):
        start_offset = round(total_days * elapsed_weight / weights_total)
        elapsed_weight += stage['weight']
        end_offset = round(total_days * elapsed_weight / weights_total)
        stage_effort = stage_efforts[stage_index]
        risks = [dict(risk) for risk in stage['risks']]
        if stage['key'] == 'main_implementation' and technology_risk:
            risks.append({
                'title': 'Hardware or device integration delay',
                'description': 'The submitted technology stack includes hardware or edge components.',
                'mitigation': 'Validate device access, drivers, power, and deployment constraints before feature work.',
            })
        elif stage['key'] == 'dataset_validation' and len(technologies) > 3:
            risks.append({
                'title': 'Complex stack raises setup effort',
                'description': f'{len(technologies)} submitted technologies may require extra data and environment integration.',
                'mitigation': 'Pin versions and document one repeatable environment before collection begins.',
            })
        milestone_recommendations = (
            normalized_recommendations
            if stage['key'] in {'main_implementation', 'evaluation'}
            else []
        )
        milestones.append({
            'id': stage['id'],
            'key': stage['key'],
            'title': stage['title'],
            'description': stage['description'],
            'start_date': (schedule_start + timedelta(days=start_offset)).isoformat(),
            'due_date': (schedule_start + timedelta(days=max(start_offset, end_offset - 1))).isoformat(),
            'effort_days': stage_effort,
            'owner': 'Unassigned',
            'status': 'not_started',
            'depends_on': list(stage['dependencies']),
            'risks': risks,
            'technologies': technologies if stage['technology_stage'] else [],
            'recommendations': milestone_recommendations,
        })
    adjustment_notes = [
        f'{level} baseline schedule: {level_weeks} weeks and {base_effort} person-days.',
    ]
    if technology_adjustment_weeks:
        adjustment_notes.append(
            f'{len(technologies)} submitted technologies add {technology_adjustment_weeks} schedule weeks '
            'and a proportional effort allowance.'
        )
    else:
        adjustment_notes.append(
            f'{len(technologies)} submitted technologies fit within the baseline schedule allowance.'
        )
    return {
        'project_level': level,
        'technologies': technologies,
        'schedule_start': schedule_start.isoformat(),
        'total_duration_weeks': duration_weeks,
        'total_effort_days': effort_days,
        'adjustment_notes': adjustment_notes,
        'milestones': milestones,
    }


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

    roadmap = None
    if 'roadmap' in value:
        roadmap, error = _validate_roadmap(value['roadmap'])
        if error:
            return None, error
    plan = {
        'schema_version': 2 if roadmap is not None else 1,
        'title': title,
        'overview': overview,
        'evidence_ids': evidence_ids,
    }
    if 'roadmap' in value:
        plan['roadmap'] = roadmap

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
    roadmap = plan.get('roadmap')
    if roadmap:
        lines.extend([
            '## Project milestone roadmap',
            '',
            f"- Project level: {roadmap['project_level']}",
            f"- Schedule start: {roadmap['schedule_start']}",
            f"- Total duration: {roadmap['total_duration_weeks']} weeks",
            f"- Total effort: {roadmap['total_effort_days']} person-days",
            '',
        ])
        for milestone in roadmap['milestones']:
            dependencies = ', '.join(milestone['depends_on']) or 'None'
            technologies = ', '.join(milestone['technologies']) or 'None specified'
            lines.extend([
                f"### {milestone['title']}",
                '',
                f"- Status: {milestone['status']}",
                f"- Dates: {milestone['start_date']} to {milestone['due_date']}",
                f"- Effort: {milestone['effort_days']} person-days",
                f"- Owner: {milestone['owner']}",
                f"- Dependencies: {dependencies}",
                f"- Technologies: {technologies}",
                f"- Scope: {milestone['description']}",
            ])
            for risk in milestone['risks']:
                lines.append(
                    f"- Risk: {risk['title']} — {risk['description']} "
                    f"Mitigation: {risk['mitigation']}"
                )
            for recommendation in milestone['recommendations']:
                evidence = ', '.join(map(str, recommendation['evidence_ids'])) or 'None recorded'
                lines.append(
                    f"- Linked recommendation: {recommendation['feature']} "
                    f"(ID: {recommendation['id']}; evidence IDs: {evidence})"
                )
            lines.append('')
        if roadmap['adjustment_notes']:
            lines.extend(['### Schedule adjustments', ''])
            lines.extend(f'- {note}' for note in roadmap['adjustment_notes'])
            lines.append('')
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
