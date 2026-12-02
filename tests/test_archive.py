from pathlib import Path

from typer.testing import CliRunner

from integration_evals.artifacts import digest
from integration_evals.cli import app
from integration_evals.models import Mode, Origin, Outcome, Status, Suite
from tests.test_evidence_claims import artifact, context_for, controlled_case
from tests.test_reporting import absent_assembly


def test_archived_claim_requires_frozen_case_rules(tmp_path: Path) -> None:
    # Given an otherwise valid archive and independently supplied case contract.
    case = controlled_case()
    suite = Suite(cases=(case,))
    context = context_for(tmp_path, Mode.LIVE)
    item = artifact(case, context).model_copy(update={"origin": Origin.LIVE})
    _ = (tmp_path / item.path).write_bytes(b'{"result":"controlled"}')
    baseline = absent_assembly()
    result = baseline.results[0].model_copy(
        update={
            "case_id": case.id,
            "requirements": case.requirements,
            "outcome": Outcome.PASSED,
            "criterion_status": Status.IN_PROGRESS,
            "mode": Mode.LIVE,
            "origin": Origin.LIVE,
            "evidence_ids": (item.id,),
            "reason": None,
            "cleanup_status": "passed",
            "exit_code": 0,
            "output_digest": digest(b"fixture response"),
        }
    )
    other = context.assembly.components[0].model_copy(update={"repository": "cost-intelligence"})
    run = baseline.model_copy(
        update={
            "id": context.run_id,
            "components": (*context.assembly.components, other),
            "results": (result,),
            "evidence": (item,),
            "selected_case_ids": (case.id,),
            "suite_digest": digest(suite.model_dump_json().encode()),
        }
    )
    receipt = tmp_path / "run.json"
    contract = tmp_path / "trusted-suite.json"
    _ = contract.write_text(suite.model_dump_json(), encoding="utf-8")
    _ = receipt.write_text(run.model_dump_json(), encoding="utf-8")
    command = ["inspect", str(receipt), "--suite", str(contract)]
    cli = CliRunner()
    positive = cli.invoke(app, command)
    assert positive.exit_code == 0, positive.output
    assert f"Validated immutable receipt {run.id}" in positive.output

    def reject(reason: str, update: dict[str, object]) -> None:
        changed = run.model_copy(update=update)
        _ = receipt.write_text(changed.model_dump_json(), encoding="utf-8")
        rejected = cli.invoke(app, command)
        assert rejected.exit_code == 1, rejected.output
        assert reason in rejected.output, rejected.output

    for reason, field, value in (
        ("wrong_output_producer", "component", other.repository),
        ("required_output_kind_missing", "kind", "forecast"),
        ("synthetic_claims_real_execution", "origin", Origin.SYNTHETIC),
    ):
        reject(reason, {"evidence": (item.model_copy(update={field: value}),)})
    reject(
        "passed_case_missing_evidence",
        {"evidence": (), "results": (result.model_copy(update={"evidence_ids": ()}),)},
    )
    reject("archived_suite_pin_mismatch", {"suite_digest": digest(b"different contract")})
    reject(
        "archived_case_contract_mismatch",
        {
            "results": (
                result.model_copy(update={"requirements": (*case.requirements, "unrelated")}),
            )
        },
    )

    larger = Suite(cases=(case, case.model_copy(update={"id": "extra"})))
    _ = contract.write_text(larger.model_dump_json(), encoding="utf-8")
    reject(
        "archived_case_scope_mismatch", {"suite_digest": digest(larger.model_dump_json().encode())}
    )
