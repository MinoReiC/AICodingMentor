MODEL_NAME = "intfloat/multilingual-e5-small"
MODEL_REVISION = "fd1525a9fd15316a2d503bf26ab031a61d056e98"
DIMENSION = 384
PASSAGE_PREFIX = "passage: "
QUERY_PREFIX = "query: "


class Embedder:
    def __init__(self, device: str | None = None, local_files_only: bool = False):
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(
            MODEL_NAME, revision=MODEL_REVISION, device=device,
            local_files_only=local_files_only, trust_remote_code=False,
            model_kwargs={"use_safetensors": True},
        )
        self.tokenizer = self.model.tokenizer
        self.max_tokens = self.model.max_seq_length
        if not self.tokenizer.is_fast or not self.max_tokens:
            raise RuntimeError("Model must provide a fast tokenizer and a token limit.")

    def passage_length(self, text: str) -> int:
        return len(self.tokenizer(PASSAGE_PREFIX + text, truncation=False)["input_ids"])

    def _encode(self, texts: list[str], batch_size: int):
        return self.model.encode(
            texts, batch_size=batch_size, normalize_embeddings=True,
            convert_to_numpy=True, show_progress_bar=False,
        )

    def passages(self, texts: list[str], batch_size: int):
        return self._encode([PASSAGE_PREFIX + text for text in texts], batch_size)

    def _clip_query_part(self, text: str, budget: int) -> str:
        offsets = self.tokenizer(
            text, add_special_tokens=False, truncation=True, max_length=budget,
            return_offsets_mapping=True,
        )["offset_mapping"]
        return text[:max((end for _, end in offsets), default=0)].rstrip()

    def query(self, text: str, *, code_context: str = ""):
        text = text.strip()
        code_context = code_context.rstrip()
        if not text and not code_context:
            raise ValueError("Query must contain a question or code context.")
        if code_context:
            template = QUERY_PREFIX + "Question: {}\nCode:\n{}"
            # Keep room for both fields, the labels, and retokenization at field boundaries.
            budget = self.max_tokens - len(
                self.tokenizer(template.format("", ""), truncation=False)["input_ids"]
            ) - 8
            question_budget = min(budget // 2, len(
                self.tokenizer(
                    text, add_special_tokens=False, truncation=True, max_length=budget // 2,
                )["input_ids"]
            ))
            question = self._clip_query_part(text, question_budget) if question_budget else ""
            code = self._clip_query_part(code_context, budget - question_budget)
            prefixed = template.format(question, code)
        else:
            prefixed = QUERY_PREFIX + text
        if len(self.tokenizer(prefixed, truncation=False)["input_ids"]) > self.max_tokens:
            raise ValueError(f"Query exceeds the model limit of {self.max_tokens} tokens.")
        return self._encode([prefixed], 1)
