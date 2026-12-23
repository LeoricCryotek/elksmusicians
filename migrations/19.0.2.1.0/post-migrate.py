"""Give dates made before per-date rates a rate from their pay: $200 Friday night, $150 weeknight, else special."""


def migrate(cr, version):
    cr.execute("""
        UPDATE elks_musician_performance
           SET rate_type = CASE WHEN amount = 200 THEN 'friday' WHEN amount = 150 THEN 'weeknight' ELSE 'special' END
         WHERE rate_type IS NULL
    """)
