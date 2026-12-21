# Copilot fixtures

`receipt.fixture` is byte-for-byte output from the actual CPP receipt writer
in `test_actual_launcher_output_feeds_receipt_writer_and_validator`, captured
on 2026-12-11. That test runs the actual launcher on a synthetic Git repository
with a local fake Claude executable and fake gateway, then passes its output
through authenticated writer refetch and required receipt validation. The
receipt is a real CPP output over synthetic runtime evidence. It does not
qualify the Kyle gateway producer, which must supply its separately committed
`copilot_gateway/test/fixtures/cpp-receipt-producer.json` capture.

The gateway envelope fixture is hand-built against the agreed schema pending
that producer capture. The bad-case files describe explicit mutations; tests
and registered controls assert each planted value before evaluating it.
`child-streams.fixture` also contains named terminal/tool/session negative
inputs. No fixture contains real credentials or calls a live service.
