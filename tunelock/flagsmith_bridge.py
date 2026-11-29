"""Strict boundary around Flagsmith's experiment SDK.

Online mode does not silently fall back to fake flags. No management token is
needed to serve flags; management changes are gated in `workflow.py`.
"""
import json
import os
import inspect
from .core import SearchConfig
from .connection import settings

FLAG_NAME = "tunelock_search_policy"

class LiveFlags:
    def __init__(self, environment_key=None, api_url=None, events_url=None):
        cfg=settings()
        key=environment_key or cfg["FLAGSMITH_ENVIRONMENT_KEY"]
        if not key: raise RuntimeError("FLAGSMITH_ENVIRONMENT_KEY required for live Flagsmith experiment")
        try:
            from flagsmith import Flagsmith
        except ImportError as e:
            raise RuntimeError("Install live integration: pip install -r requirements-live.txt") from e
        kwargs={"environment_key":key,"enable_events":True}
        api=api_url or cfg["FLAGSMITH_SDK_API_URL"]
        if api: kwargs["api_url"]=api.rstrip("/") + "/"
        from flagsmith.analytics import EventProcessorConfig
        # SDK 6.6+ buffers exposure/conversion events in memory. A buffer of 1
        # drops events when a fast benchmark outruns the network worker.
        # Use an ordinary batch size and periodically flush in the runner.
        options={"max_buffer_items":1000,"flush_interval_seconds":2.0}
        events=events_url or cfg["FLAGSMITH_EVENTS_URL"]
        if events:
            # Accommodate different released SDK parameter names, and fail closed.
            names=inspect.signature(EventProcessorConfig).parameters
            url_param=next((n for n in ("events_url", "base_url", "url", "events_api_url") if n in names), None)
            if url_param is None:
                raise RuntimeError("Installed Flagsmith SDK cannot configure a self-hosted events URL")
            options[url_param]=events
        kwargs["event_processor_config"]=EventProcessorConfig(**options)
        self.client=Flagsmith(**kwargs)

    def resolve(self, identity):
        flag=self.client.get_experiment_flag(FLAG_NAME, identifier=identity)
        if not flag or not getattr(flag,"enabled",True):
            raise RuntimeError(f"Flagsmith flag {FLAG_NAME} missing or disabled")
        value=flag.get_value() if callable(getattr(flag,"get_value",None)) else getattr(flag,"value",None)
        config=SearchConfig.parse(value)
        experiment=getattr(flag,"experiment",None)
        enrolled=(bool(experiment.get("in_experiment")) if isinstance(experiment,dict)
                  else bool(getattr(experiment,"in_experiment",False)))
        return config, enrolled

    def event(self, name, identity, value=None):
        self.client.track_event(name, identifier=identity, value=value)

    def flush(self):
        """Ask the official SDK to deliver events before more trials are queued.

        This returns after SDK delivery attempts, NOT warehouse ingestion.
        """
        flush=getattr(self.client, "flush_events", None)
        if not callable(flush):
            raise RuntimeError("Flagsmith Python SDK lacks flush_events; install flagsmith>=6.6")
        flush()

    def close(self):
        """Give the SDK time to drain its final batch before process exit.

        A successful SDK close is still not proof that the Flagsmith warehouse
        has processed every event. Verify official experiment results separately.
        """
        close=getattr(self.client, "close", None)
        if not callable(close):
            raise RuntimeError("Flagsmith Python SDK lacks close; install flagsmith>=6.6")
        close(timeout_seconds=30.0)
