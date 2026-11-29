import unittest
from paper_inbox import normalise, markdown_for

class CitationMetadata(unittest.TestCase):
    def record(self, parts, kind):
        return normalise({"DOI":"10.2000/paper","title":["LLM agents for tool calling"],
                          "published":{"date-parts":[parts]},"type":kind},"agents")

    def test_date_precision_in_a_reading_brief(self):
        for parts, date in (([2026],"2026"),([2026,9],"2026-09"),([2026,9,2],"2026-09-02")):
            row=self.record(parts,"proceedings-article")
            self.assertEqual(row["publication_date"],date)
            self.assertIn("Published: "+date, markdown_for("agents",[row]))
            self.assertIn("Type: proceedings article", markdown_for("agents",[row]))

    def test_unknown_and_malformed_metadata_does_not_become_citation(self):
        for parts in ([2025,2,29],[True],["2026"],[2026,13],[]):
            row=self.record(parts,"[label](https://example.org)")
            self.assertNotIn("publication_date",row)
            self.assertNotIn("work_type",row)
            self.assertNotIn("Published:",markdown_for("agents",[row]))

    def test_same_title_references_are_grouped_but_not_discarded(self):
        rows=[]
        for doi,title in (("10.2000/a","Retrieval-Augmented Generation"),
                          ("10.2000/b","Retrieval‐Augmented Generation"),
                          ("10.2000/c","Retrieval-Augmented Generation 2")):
            rows.append(normalise({"DOI":doi,"title":[title]},"retrieval"))
        brief=markdown_for("retrieval",rows)
        self.assertIn("Same title, separate DOIs (2)",brief)
        self.assertEqual(brief.count("\n- "),2)
        for r in rows:
            self.assertEqual(brief.count(r["link"]),1)

    def test_title_key_preserves_meaningful_symbols(self):
        from paper_inbox import title_key
        self.assertNotEqual(title_key("LLM tools in C"),title_key("LLM tools in C++"))
        self.assertNotEqual(title_key("Clinical RAG, Part I"),title_key("Clinical RAG, Part II"))
