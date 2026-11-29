import unittest
from paper_inbox import classify

class TopicCues(unittest.TestCase):
    def test_tool_calling_does_not_require_word_agent(self):
        for title in ("Evaluation of Multi-Step Function Calling under Multi-Task Scenarios",
                      "Benchmarking Tool Retrieval for Large Language Models"):
            with self.subTest(title=title):
                out=classify(title,"agents")
                self.assertEqual(out["label"],"agent")
                self.assertIn("tool-use context",out["evidence"])
                self.assertEqual(classify(title,"retrieval")["label"],"other")

    def test_rag_abbreviation_needs_technical_context(self):
        self.assertEqual(classify("Language Bias in Multilingual RAG","retrieval")["label"],"agent")
        self.assertEqual(classify("A RAG prompt for red amber green service ratings","retrieval")["label"],"other")
        self.assertEqual(classify("RAG: a maintenance dashboard for deliveries","retrieval")["label"],"other")

    def test_hard_negatives_preserve_boundaries(self):
        for title in ("A Benchmark for Automated Tool Use in Robotic Machining",
                      "Benchmarking Function Calling in Embedded Operating Systems",
                      "Public service multi-agent energy routing and disaster logistics"):
            with self.subTest(title=title):
                self.assertEqual(classify(title,"agents")["label"],"other")
