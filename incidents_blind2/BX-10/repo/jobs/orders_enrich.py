def run(spark, date=None, start=None, end=None, mode='merge'):
    orders = spark.table('main.raw.orders')
    fx = spark.table('main.ref.fx_rates')
    df = orders.join(fx, on=[orders.order_date == fx.rate_date, orders.currency == fx.currency])
    if mode == 'replaceWhere':
        df.write.format('delta').mode('overwrite').option('replaceWhere', f"order_date BETWEEN '{start}' AND '{end}'").saveAsTable('main.sales.orders_enriched')
    else:
        merge_into(df, 'main.sales.orders_enriched', date)
