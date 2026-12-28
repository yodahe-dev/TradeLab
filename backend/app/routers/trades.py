# Inside create_trade after resolving account & pair:
res_u = body.result.upper()
if res_u == "TP":
    pnl_val = float(body.pnl_amount if body.pnl_amount is not None else abs(tp_amt))
    realized_rr = planned_rr
    win_inc, loss_inc, be_inc = 1, 0, 0
elif res_u == "SL":
    pnl_val = float(body.pnl_amount if body.pnl_amount is not None else -abs(sl_amt))
    realized_rr = -abs(planned_rr) if planned_rr is not None else -1.0
    win_inc, loss_inc, be_inc = 0, 1, 0
elif res_u == "BE":
    pnl_val = float(body.pnl_amount if body.pnl_amount is not None else 0.0)
    realized_rr = 0.0
    win_inc, loss_inc, be_inc = 0, 0, 1
elif res_u == "MANUAL":
    pnl_val = float(body.pnl_amount if body.pnl_amount is not None else 0.0)
    realized_rr = None
    win_inc = 1 if pnl_val > 0 else 0
    loss_inc = 1 if pnl_val < 0 else 0
    be_inc = 1 if pnl_val == 0 else 0
else:
    pnl_val = float(body.pnl_amount if body.pnl_amount is not None else 0.0)
    realized_rr = None
    win_inc = loss_inc = be_inc = 0