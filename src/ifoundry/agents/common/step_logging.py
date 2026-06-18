"""Step-based logging helpers for consistent workflow tracing."""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps
import inspect
from typing import TypeVar

F = TypeVar("F", bound=Callable[..., object])


def log_step(logger: object, step_number: int, title: str) -> None:
    """Log a canonical step marker.

    Args:
        logger: Logger-like object with ``info`` method.
        step_number: Sequential step index.
        title: Human-readable step title.
    """
    logger.info("STEP %d: %s", step_number, title)


def log_substep(logger: object, message: str) -> None:
    """Log a canonical substep marker."""
    logger.info("  - %s", message)


def step_logged(step_number: int, title: str, logger_attr: str = "logger") -> Callable[[F], F]:
    """Decorator to auto-log a numbered step when a function starts.

    Works for both sync and async functions. The wrapped function can use a
    module-level ``logger`` variable by default, or a custom logger can be
    supplied via ``logger_attr``.

    Args:
        step_number: Sequential step index.
        title: Human-readable step title.
        logger_attr: Name of logger object in function globals.

    Returns:
        Decorator that logs the step marker before function execution.
    """

    def decorator(func: F) -> F:
        if _is_async(func):

            @wraps(func)
            async def async_wrapper(*args: object, **kwargs: object) -> object:
                candidate_logger = _resolve_logger(func, logger_attr)
                log_step(candidate_logger, step_number, title)
                return await func(*args, **kwargs)

            return async_wrapper  # type: ignore[return-value]

        @wraps(func)
        def sync_wrapper(*args: object, **kwargs: object) -> object:
            candidate_logger = _resolve_logger(func, logger_attr)
            log_step(candidate_logger, step_number, title)
            return func(*args, **kwargs)

        return sync_wrapper  # type: ignore[return-value]

    return decorator


def _is_async(func: Callable[..., object]) -> bool:
    """Return True when callable returns an awaitable coroutine."""
    return inspect.iscoroutinefunction(func)


def _resolve_logger(func: Callable[..., object], logger_attr: str) -> object:
    """Resolve logger object from function globals at call time."""
    candidate_logger = func.__globals__.get(logger_attr)
    if candidate_logger is None:
        raise ValueError(
            f"step_logged could not find logger '{logger_attr}' in globals for {func.__name__}"
        )
    return candidate_logger
