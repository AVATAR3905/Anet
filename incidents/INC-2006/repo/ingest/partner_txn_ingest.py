"""Beam batch job: partner transaction CSV -> BigQuery raw + quarantine."""
import csv, datetime as dt, logging
import apache_beam as beam

CFG = load_config("config/partner_txn_ingest.yaml")
DATE_FMT = CFG["parse"]["date_columns"]["txn_date"]


class ParseAndValidate(beam.DoFn):
    REJECTS = "rejects"

    def process(self, line):
        rec = dict(zip(HEADER, next(csv.reader([line]))))
        try:
            rec["txn_date"] = dt.datetime.strptime(rec["txn_date"], DATE_FMT).date().isoformat()
            rec["amount"] = float(rec["amount"])
        except (ValueError, KeyError) as exc:
            logging.warning("quarantined row txn_id=%s reason=%s", rec.get("txn_id"), exc)
            yield beam.pvalue.TaggedOutput(self.REJECTS, {**rec, "reject_reason": str(exc)})
            return
        yield rec


def run(argv=None):
    with beam.Pipeline(options=build_options(argv)) as p:
        lines = p | beam.io.ReadFromText(src_path(), skip_header_lines=1)
        out = lines | beam.ParDo(ParseAndValidate()).with_outputs(ParseAndValidate.REJECTS, main="ok")
        out.ok | "WriteRaw" >> beam.io.WriteToBigQuery(CFG["sink"]["table"], write_disposition="WRITE_APPEND")
        out.rejects | "WriteRejects" >> beam.io.WriteToBigQuery(CFG["validation"]["quarantine_table"])
    enforce_reject_rate(CFG["validation"]["max_reject_rate"])
