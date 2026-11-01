from __future__ import annotations


class PiCompanionError(RuntimeError):
    pass


class DocPinTransportError(PiCompanionError):
    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class TerminalResultDeliveryError(PiCompanionError):
    def __init__(self) -> None:
        super().__init__("terminal result delivery failed")


class RequestClaimError(PiCompanionError):
    pass


class PiExecutionError(PiCompanionError):
    def __init__(self, message: str, *, code: str = "pi_execution_failed",
                 evidence_trace: dict[str, object] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.evidence_trace = evidence_trace


class PiAnswerTimeoutError(PiExecutionError):
    def __init__(self, message: str, runtime_metrics: dict[str, object] | None = None) -> None:
        super().__init__(message)
        self.runtime_metrics = runtime_metrics
