"""Synthetic collection packets and controls for isolated regression tests."""

import uuid

LIMITS = {
    "min_interval_seconds": 1,
    "max_concurrent": 1,
    "period_seconds": 60,
    "max_requests": 12,
}


def control_payload(action, version):
    reason = {
        "pause": "operator_pause",
        "resume": "operator_resume",
        "resume_source": "operator_recovery",
        "resume_product": "operator_recovery",
        "redeliver": "operator_recovery",
    }[action]
    return dict(
        action=action, request_id=str(uuid.uuid4()), reason_code=reason, expected_version=version
    )


def city_packet(at, code="001", aqi=43):
    return {
        "Area": "Fixture " + code,
        "CityCode": code,
        "TimePoint": at.isoformat(),
        "AQI": aqi,
        "PM2_5": 12,
        "PM10": 23,
        "SO2": 5,
        "NO2": 7,
        "CO": "0.31",
        "O3": 34,
    }
