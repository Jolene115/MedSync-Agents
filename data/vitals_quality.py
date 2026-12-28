"""Checks vital signs against physiological limits, for every patient.

Readings outside the limits are sensor artifacts (a disconnected probe, a flushed
arterial line, a typing error) and are left out. The exception is a zero that shows up
in two or more different vitals at about the same time. That is what a cardiac arrest
looks like, so those readings are kept and flagged for a clinician to check.
"""
import pandas as pd

# vital -> (lowest possible, highest possible, MIMIC item IDs)
LIMITS = {
    "Heart Rate": (1, 300, (211, 220045)),
    "SpO2": (1, 100, (646, 220277)),
    "Blood Pressure": (1, 300, (
        51, 455, 442, 6701, 220050, 220179, 224167, 227243, 225309,     # systolic
        8368, 8441, 8440, 8555, 220051, 220180, 224643, 227242, 225310,  # diastolic
        52, 456, 443, 6702, 6927, 220052, 220181, 225312,                # mean
    )),
}
# A respiratory rate of 0 can be real (apnea), so it is never left out. It only counts
# as a second vital at zero.
RESPIRATORY_RATE_IDS = (618, 220210)
ARREST_WINDOW = pd.Timedelta(minutes=10)

VITAL_BY_ITEM = {item: vital for vital, (_, _, items) in LIMITS.items() for item in items}


def check_vitals(df):
    """Returns (rows to use, data-hygiene record). Expects itemid, valuenum and a
    datetime charttime. The record can be saved as JSON."""
    vital = df["itemid"].map(VITAL_BY_ITEM)
    value = pd.to_numeric(df["valuenum"], errors="coerce")
    low = vital.map({name: limits[0] for name, limits in LIMITS.items()})
    high = vital.map({name: limits[1] for name, limits in LIMITS.items()})
    outside = (value < low) | (value > high)

    kind = vital.mask(df["itemid"].isin(RESPIRATORY_RATE_IDS), "Respiratory Rate")
    zeros = pd.DataFrame({"kind": kind, "time": df["charttime"]})[(value == 0) & kind.notna()]

    def other_vital_is_zero(index):
        near = (zeros["time"] - df.at[index, "charttime"]).abs() <= ARREST_WINDOW
        return (zeros.loc[near, "kind"] != kind[index]).any()

    excluded, flagged = [], []
    for index in df.index[outside]:
        reading = value[index]
        possible_arrest = reading == 0 and other_vital_is_zero(index)
        (flagged if possible_arrest else excluded).append((index, {
            "row_id": int(df.at[index, "row_id"]),
            "itemid": int(df.at[index, "itemid"]),
            "vital": vital[index],
            "charttime": df.at[index, "charttime"].isoformat(),
            "value": float(reading),
            "reason": (
                "Zero in more than one vital at the same time: possible cardiac arrest" if possible_arrest
                else f"Outside possible range {low[index]:g}-{high[index]:g}"
            ),
        }))

    record = {
        "limits": {name: [limits[0], limits[1]] for name, limits in LIMITS.items()},
        "excluded_count": len(excluded),
        "excluded": [entry for _, entry in excluded],
        "flagged_count": len(flagged),
        "flagged": [entry for _, entry in flagged],
    }
    return df.drop(index=[index for index, _ in excluded]), record
