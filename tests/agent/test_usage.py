import unittest

from garmrr.agent.models.usage import spent
from garmrr.server.models.presentation import price, priced, repriced, used


def session(model="grok:grok-4.7", read=1_000_000, out=100_000, thinking=0, total=None, **cache):
    return dict(model=model, usage=dict(prompt_tokens=read, completion_tokens=out, reasoning_tokens=thinking,
                                        total_tokens=read + out if total is None else total, **cache))


class UsageTests(unittest.TestCase):
    def test_cached_input_costs_less(self):
        self.assertAlmostEqual(spent([session()])["cost"], 2.60)
        self.assertAlmostEqual(spent([session(cache_read_tokens=800_000)])["cost"], 0.40 + 0.40 + 0.60)

    def test_thinking_is_paid_once_wherever_the_provider_counts_it(self):
        inside = spent([session(out=100_000, thinking=60_000)])
        beside = spent([session(out=40_000, thinking=60_000, total=1_100_000)])
        self.assertEqual(inside, beside)
        self.assertEqual(inside["output_tokens"], 100_000)
        self.assertAlmostEqual(inside["cost"], 2.60)

    def test_each_helper_is_paid_at_the_price_of_its_model(self):
        both = spent([session(), session("openai:gpt-5.4-mini")])
        self.assertEqual((both["input_tokens"], both["output_tokens"]), (2_000_000, 200_000))
        self.assertAlmostEqual(both["cost"], 2.60 + 0.75 + 0.45)

    def test_an_unknown_price_is_not_shown_as_free(self):
        for model in ("vercel:openai/gpt-5.4-mini", None):
            with self.subTest(model):
                part = spent([session(), session(model)])
                self.assertIsNone(part["cost"])
                self.assertEqual(used(part), "This review used 2,000,000 input and 200,000 output tokens")

    def test_a_session_that_never_reached_the_model_adds_nothing(self):
        self.assertIsNone(spent([dict(model="grok:grok-4.7"), session(read=0, out=0)]))
        self.assertEqual(spent([session(), session(None, read=0, out=0)]), spent([session()]))

    def test_the_line_people_read(self):
        self.assertEqual(used(spent([session(read=41_250, out=1_804, cache_read_tokens=33_000)])),
                         "This review used 41,250 input (80% cached) and 1,804 output tokens, about $0.04")

    def test_the_price_in_the_overview_can_be_read_and_raised(self):
        shown = f"- It cost {priced(1.5)} so far\n- This review used 1 token, about $9.00"
        self.assertEqual((price(shown), price("Used 1 token, about $9.00")), (1.5, 0))
        self.assertEqual(repriced(shown, 12.25), f"- It cost {priced(12.25)} so far\n- This review used 1 token, about $9.00")
        self.assertEqual(repriced("No price", 2), "No price")


if __name__ == "__main__":
    unittest.main()
