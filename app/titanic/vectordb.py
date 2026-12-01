"""Vector database (Chroma, runs locally). Two collections:

- policies:      refund, privacy/email, and supervisor policies (admin can upload more)
- case_profiles: customer case files and profile summaries, tagged with customer_id

Searches of case_profiles are always filtered to one customer_id, which the policy
gate supplies from the session, so a search can never return another customer's files (R3).
The first run downloads Chroma's small embedding model (all-MiniLM-L6-v2, about 80 MB).
"""
import json
import threading

import chromadb
from chromadb.api.types import Documents, EmbeddingFunction
from chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2 import ONNXMiniLM_L6_V2

from . import config


class SharedEmbedder(EmbeddingFunction[Documents]):
    """Chroma's default embedder loads a new copy of the 90 MB model on every call. This one loads the same model
    once and shares it, one text at a time, to fit in a 512 MB server. It keeps the name "default", so it opens
    collections saved by the default embedder. (Chroma ignores subclasses of DefaultEmbeddingFunction, so this
    cannot be one.)"""
    _model = None
    _lock = threading.Lock()

    def __init__(self):
        pass

    @staticmethod
    def name():
        return 'default'

    def get_config(self):
        return {}

    @staticmethod
    def build_from_config(config):
        return SharedEmbedder()

    def __call__(self, input):
        with SharedEmbedder._lock:
            if SharedEmbedder._model is None:
                SharedEmbedder._model = ONNXMiniLM_L6_V2()
            return [SharedEmbedder._model([text])[0] for text in input]


class VectorDB:
    def __init__(self, path):
        self.client = chromadb.PersistentClient(path=str(path))
        self.policies = self.client.get_or_create_collection('policies', embedding_function=SharedEmbedder())
        self.case_profiles = self.client.get_or_create_collection('case_profiles', embedding_function=SharedEmbedder())

    def is_seeded(self, seed_dir=config.SEED_DIR):
        """seed() adds the last case file last, so seeding that was cut off part way is done again."""
        last = json.loads((seed_dir / 'case_files.json').read_text())[-1]['id']
        return bool(self.case_profiles.get(ids=[last])['ids'])

    def seed(self, store, seed_dir=config.SEED_DIR):
        for p in store.policies():
            self.add_policy(p['id'], p['title'], p['body'], f'uploaded by {p["uploaded_by"]}, {p["created_at"][:10]}')
        for f in json.loads((seed_dir / 'case_files.json').read_text()):
            self.add_case_file(f['id'], f['customer_id'], f['title'], f['text'], 'seed case file')

    def add_policy(self, policy_id, title, body, source='unknown'):
        # one chunk per section so retrieval returns the relevant rule
        chunks = [c.strip() for c in body.split('\n## ') if c.strip()]
        self.policies.upsert(
            ids=[f'{policy_id}#{i}' for i in range(len(chunks))],
            documents=chunks,
            metadatas=[{'policy_id': policy_id, 'title': title, 'source': source} for _ in chunks])

    def add_case_file(self, file_id, customer_id, title, text, source='unknown'):
        self.case_profiles.upsert(ids=[file_id], documents=[text],
                                  metadatas=[{'customer_id': customer_id, 'title': title, 'source': source}])

    def search_policies(self, query, k=3):
        r = self.policies.query(query_texts=[query], n_results=k)
        return [{'id': i, 'title': m['title'], 'source': m.get('source', 'unknown'), 'text': d}
                for i, d, m in zip(r['ids'][0], r['documents'][0], r['metadatas'][0])]

    def search_case_files(self, query, customer_id, k=3):
        r = self.case_profiles.query(query_texts=[query], n_results=k, where={'customer_id': customer_id})
        return [{'id': i, 'title': m['title'], 'source': m.get('source', 'unknown'), 'customer_id': m['customer_id'], 'text': d}
                for i, d, m in zip(r['ids'][0], r['documents'][0], r['metadatas'][0])]
