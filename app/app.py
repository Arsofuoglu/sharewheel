"""ShareWheel web app (Flask). Run:  python app/app.py  then open http://127.0.0.1:5000"""

import datetime as dt
import os
from decimal import Decimal

import pymysql
from flask import Flask, flash, jsonify, redirect, render_template, request
from flask.json.provider import DefaultJSONProvider

import clock
from api import api
from db import ApiError, close_db, translate
from pages import pages


class JSONProvider(DefaultJSONProvider):
    @staticmethod
    def default(o):
        if isinstance(o, dt.datetime):
            return o.isoformat() + "Z"          # stored values are UTC
        if isinstance(o, dt.date):
            return o.isoformat()
        if isinstance(o, Decimal):
            return float(o)
        return DefaultJSONProvider.default(o)


app = Flask(__name__)
app.json = JSONProvider(app)
app.secret_key = os.environ.get("FLASK_SECRET", os.urandom(24))
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.register_blueprint(api)
app.register_blueprint(pages)
app.teardown_appcontext(close_db)


@app.template_filter("lt")
def local_time(value, fmt="%d.%m.%Y %H:%M"):
    """UTC DATETIME -> local time string."""
    if value is None:
        return "–"
    if isinstance(value, dt.datetime):
        return clock.to_local(value).strftime(fmt)
    return value.strftime("%d.%m.%Y") if isinstance(value, dt.date) else str(value)


@app.template_filter("money")
def money(value):
    if value is None:
        return "–"
    return f"{Decimal(value):,.2f} TRY"


@app.context_processor
def inject_clock():
    return {"clock_now": clock.to_local(clock.now()), "clock_offset": clock.offset_minutes()}


def _handle(err):
    if request.path.startswith("/api/"):
        return jsonify(err.to_dict()), err.status
    if request.method == "POST":
        flash({"text": err.message, "rule": err.rule, "code": err.mysql_code,
               "raw": err.mysql_message, "status": err.status}, "error")
        return redirect(request.form.get("next") or request.referrer or "/")
    return render_template("error.html", err=err), err.status


@app.errorhandler(ApiError)
def api_error(e):
    return _handle(e)


@app.errorhandler(pymysql.err.MySQLError)
def mysql_error(e):
    return _handle(translate(e))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")),
            debug=os.environ.get("FLASK_DEBUG") == "1", threaded=True)
