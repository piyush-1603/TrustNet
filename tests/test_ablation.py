from unittest.mock import Mock

import pytest
import requests

from trustnet import ablation
from trustnet.campaigns import pr_text


def fake_model(spam_texts):
    """A stand-in model that gives every reworded spam text the same direction and each other text its own."""
    seen = {}

    def post(url, json, timeout):
        vectors = []
        for text in json['input']:
            vector = [0.0] * 64
            vector[0 if text in spam_texts else 1 + seen.setdefault(text, len(seen))] = 1.0
            vectors.append(vector)
        return Mock(json=lambda: {'embeddings': vectors})
    return post


def test_the_shared_link_gives_reworded_spam_away_without_any_model(monkeypatch):
    monkeypatch.setattr('trustnet.similarity.requests.post', Mock(side_effect=requests.ConnectionError()))
    result = ablation.run()
    assert result['same_link'] == {'flagged_without_model': 12, 'honest_flagged': 0}
    assert result['words_only']['flagged_without_model'] == 0
    assert result['model_available'] is False and result['words_only']['similar_with_model'] is None  # nothing is invented


def test_similar_meaning_is_reported_but_never_flagged(monkeypatch):
    net = ablation.build_network(same_link=False)
    spam_texts = {pr_text(pr) for pr in net.prs if pr.id.startswith('spam-')}
    monkeypatch.setattr('trustnet.similarity.requests.post', fake_model(spam_texts))
    words = ablation.run()['words_only']
    assert words['similar_with_model'] == 12 and words['honest_similar_with_model'] == 0
    assert words['flagged_with_model'] == 0


def test_the_background_prs_come_from_old_accounts_and_the_spam_from_new_ones():
    net = ablation.build_network()
    spam = [a for h, a in net.accounts.items() if h.startswith('fresh-')]
    honest = [a for h, a in net.accounts.items() if h.startswith('regular-')]
    assert len(spam) == 12 and len(honest) == len(ablation.HONEST)
    assert all(a.created_at > min(h.created_at for h in honest) for a in spam)


def ollama_has_the_model():
    try:
        tags = requests.get('http://localhost:11434/api/tags', timeout=2).json()
        return any(m['name'].startswith('nomic-embed-text') for m in tags.get('models', []))
    except Exception:
        return False


@pytest.mark.skipif(not ollama_has_the_model(), reason='needs Ollama running with nomic-embed-text')
def test_the_real_model_reports_most_of_the_reworded_spam_and_flags_nobody():
    result = ablation.run()
    assert result['model_available'] and result['words_only']['flagged_with_model'] == 0
    assert result['words_only']['similar_with_model'] >= 8 and result['words_only']['honest_similar_with_model'] == 0
