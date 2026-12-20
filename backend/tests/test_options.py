from app.engine.options import (
    classify_oi_buildup,
    iv_skew,
    max_pain,
    oi_walls,
    option_confirmation_score,
    put_call_ratio,
    select_strike,
    vix_regime,
)
from app.models import OIBuildup, OptionChainSnapshot, OptionStrike


def _strike(strike, call_oi, put_oi, call_iv=12.0, put_iv=12.4, call_delta=0.5, put_delta=-0.5):
    return OptionStrike(
        strike=strike,
        expiry="2026-12-24",
        call_oi=call_oi,
        put_oi=put_oi,
        call_iv=call_iv,
        put_iv=put_iv,
        call_delta=call_delta,
        put_delta=put_delta,
        call_ltp=80,
        put_ltp=78,
    )


def _chain():
    strikes = [
        _strike(24700, 80000, 220000, call_delta=0.68, put_delta=-0.32),
        _strike(24800, 120000, 180000, call_delta=0.52, put_delta=-0.48),
        _strike(24900, 210000, 90000, call_delta=0.38, put_delta=-0.62),
        _strike(25000, 260000, 70000, call_delta=0.24, put_delta=-0.76),
    ]
    return OptionChainSnapshot(
        underlying="NIFTY",
        spot=24820,
        expiry="2026-12-24",
        pcr=put_call_ratio(strikes),
        max_pain=max_pain(strikes),
        atm_iv=12.2,
        iv_skew=iv_skew(strikes, 24820),
        call_wall=oi_walls(strikes, 24820)["call_wall"],
        put_wall=oi_walls(strikes, 24820)["put_wall"],
        india_vix=13.2,
        vix_regime=vix_regime(13.2),
        strikes=strikes,
    )


def test_oi_buildup_classification():
    assert classify_oi_buildup(1.2, 5000) == OIBuildup.LONG_BUILDUP
    assert classify_oi_buildup(-1.2, 5000) == OIBuildup.SHORT_BUILDUP
    assert classify_oi_buildup(1.2, -5000) == OIBuildup.SHORT_COVERING
    assert classify_oi_buildup(-1.2, -5000) == OIBuildup.LONG_UNWINDING
    assert classify_oi_buildup(0.0, 100) == OIBuildup.NEUTRAL


def test_pcr_walls_and_max_pain():
    chain = _chain()
    assert chain.pcr > 0
    assert chain.call_wall == 25000
    assert chain.put_wall == 24700
    assert chain.max_pain in {24700, 24800, 24900, 25000}


def test_vix_regime_buckets():
    assert vix_regime(11.0) == "low_vol"
    assert vix_regime(14.0) == "normal"
    assert vix_regime(18.0) == "elevated"
    assert vix_regime(24.0) == "high_vol"


def test_select_strike_prefers_near_atm_delta():
    chain = _chain()
    call = select_strike(chain.strikes, chain.spot, "CALL")
    put = select_strike(chain.strikes, chain.spot, "PUT")
    assert call is not None and put is not None
    assert call.strike >= 24800
    assert put.strike <= 24900


def test_option_confirmation_score_bullish():
    chain = _chain()
    result = option_confirmation_score(chain, "CALL")
    assert 0 <= result["score"] <= 20
    assert result["reasons"]
