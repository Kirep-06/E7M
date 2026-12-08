CREATE TABLE IF NOT EXISTS daily_active (
  date TEXT NOT NULL,
  uid TEXT NOT NULL,
  platform TEXT NOT NULL,
  version TEXT NOT NULL,
  PRIMARY KEY (date, uid)
);

CREATE INDEX IF NOT EXISTS idx_daily_active_date_platform
  ON daily_active (date, platform);
