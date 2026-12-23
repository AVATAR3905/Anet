import pandas as pd


def parse(df, cfg):
    for c in cfg['timestamp_columns']:
        ts = pd.to_datetime(df[c])
        if ts.dt.tz is None:
            log.warning('...no UTC offset...; parsing with loader default timezone=%s', cfg['default_timezone'])
            ts = ts.dt.tz_localize(cfg['default_timezone'])
        df[c] = ts
    return df
