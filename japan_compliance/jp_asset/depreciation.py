"""日本の税法による減価償却の計算（法人税法施行令 48 条の 2・133 条・133 条の 2、措置法 67 条の 5）。

金額は円の整数で扱い、1 円未満は切り捨てる（償却限度額を超えないように）。償却率・改定償却率・保証率は
減価償却資産の耐用年数等に関する省令の別表第八・第十（rates.json）による。
"""

import json
import os
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_FLOOR, Decimal
from functools import lru_cache

STRAIGHT = "定額法"
DECLINING = "定率法"
METHODS = (STRAIGHT, DECLINING)

NORMAL = "通常の償却"
LUMP_SUM = "一括償却資産（3年）"
SMALL = "少額減価償却資産（10万円未満）"
SME_SMALL = "中小企業者等の少額減価償却資産（30万円未満）"
TREATMENTS = (NORMAL, LUMP_SUM, SMALL, SME_SMALL)
LIMITS = {LUMP_SUM: 200000, SMALL: 100000, SME_SMALL: 300000}  # 取得価額がこの額「未満」
SME_SMALL_ANNUAL_LIMIT = 3000000  # 中小企業者等の少額減価償却資産：事業年度ごとの合計（12 か月の場合）
MEMO_VALUE = 1  # 備忘価額

MIN_LIFE, MAX_LIFE = 2, 100
DECLINING_FROM = date(2012, 4, 1)  # 200% 定率法（これより前の取得は 250% 定率法・旧定率法）
STRAIGHT_FROM = date(2007, 4, 1)  # 定額法（これより前の取得は旧定額法）


@lru_cache
def rates_table() -> dict:
	with open(os.path.join(os.path.dirname(__file__), "rates.json"), encoding="utf-8") as f:
		return json.load(f)["rates"]


def rates(life: int) -> dict:
	"""{straight, declining, revised, guarantee, old_declining}。値は Decimal（ないものは None）。"""
	row = rates_table().get(str(int(life)))
	if not row:
		raise ValueError(f"耐用年数 {life} 年の償却率がありません（{MIN_LIFE}〜{MAX_LIFE} 年）。")
	return {k: (Decimal(v) if v else None) for k, v in row.items()}


def floor_yen(value) -> int:
	return int(Decimal(value).to_integral_value(rounding=ROUND_FLOOR))


@dataclass
class Year:
	"""1 事業年度の償却。amount は限度額（その年の月数で按分後）、full は 12 か月分。"""

	index: int
	months: int
	opening: int
	amount: int
	full: int
	revised: bool = False
	base: int = 0  # 定率法の改定取得価額（改定後のみ）


@dataclass
class Plan:
	cost: int
	treatment: str
	method: str | None
	life: int | None
	residual: int
	years: list[Year] = field(default_factory=list)


def guarantee_amount(cost: int, life: int) -> int | None:
	"""償却保証額＝取得価額×保証率。"""
	g = rates(life)["guarantee"]
	return floor_yen(Decimal(cost) * g) if g is not None else None


def plan(cost: int, treatment: str = NORMAL, method: str | None = None, life: int | None = None,
		first_months: int = 12, opening_book: int | None = None, revised_base: int | None = None,
		max_years: int = 200) -> Plan:
	"""事業年度ごとの償却限度額の列。

	first_months：最初の事業年度に事業の用に供していた月数（1 か月未満の端数は 1 か月）。
	opening_book：移行時など、最初の事業年度の期首帳簿価額（省略時は取得価額）。
	revised_base：移行時に既に改定償却率に切り替わっている定率法の資産の改定取得価額。
	"""
	cost = int(cost)
	if cost <= 0:
		raise ValueError("取得価額は 1 円以上にしてください。")
	if treatment in (SMALL, SME_SMALL):
		p = Plan(cost, treatment, None, None, 0)
		p.years.append(Year(0, first_months, cost, cost, cost))
		return p
	if treatment == LUMP_SUM:
		# 一括償却資産：取得価額×その事業年度の月数／36。事業の用に供した月にかかわらず 12 か月で計算する
		p = Plan(cost, treatment, None, None, 0)
		book = cost
		for i in range(3):
			amt = book if i == 2 else floor_yen(Decimal(cost) * 12 / 36)
			p.years.append(Year(i, 12, book, amt, amt))
			book -= amt
		return p
	if method not in METHODS:
		raise ValueError("償却方法は定額法か定率法にしてください。")
	r = rates(life)
	p = Plan(cost, treatment, method, int(life), MEMO_VALUE)
	book = cost if opening_book is None else int(opening_book)
	guarantee = guarantee_amount(cost, life) if method == DECLINING else None
	base = int(revised_base) if revised_base else None
	i = 0
	while book > MEMO_VALUE and i < max_years:
		months = first_months if i == 0 else 12
		revised = False
		if method == STRAIGHT:
			full = floor_yen(Decimal(cost) * r["straight"])
		else:
			pre = floor_yen(Decimal(book) * r["declining"])  # 調整前償却額
			if base is None and guarantee is not None and pre < guarantee:
				base = book  # 改定取得価額：初めて保証額を下回った年の期首帳簿価額
			if base is not None and r["revised"] is not None:
				full = floor_yen(Decimal(base) * r["revised"])
				revised = True
			else:
				full = pre
		amount = full if months == 12 else floor_yen(Decimal(full) * months / 12)
		amount = min(amount, book - MEMO_VALUE)
		if amount <= 0:
			break
		p.years.append(Year(i, months, book, amount, full, revised, base or 0))
		book -= amount
		i += 1
	return p


def months_in_use(start: date, end: date) -> int:
	"""start の月から end の月までの月数（暦に従い、1 か月未満の端数は 1 か月）。"""
	if end < start:
		return 0
	return (end.year - start.year) * 12 + end.month - start.month + 1


def disposal_amount(year: Year, months_held: int) -> int:
	"""期中に除却・売却した事業年度の償却限度額（12 か月分×保有月数／12、期首帳簿価額−備忘価額まで）。"""
	return max(0, min(floor_yen(Decimal(year.full) * months_held / 12), year.opening - MEMO_VALUE))


def old_declining_rate(life: int) -> Decimal:
	"""償却資産（固定資産税）の減価率＝旧定率法の償却率（省令 別表第七、固定資産評価基準 別表第 15）。"""
	return rates(life)["old_declining"]


def property_tax_value(cost: int, life: int, levies: int) -> int:
	"""賦課期日 levies 回目の評価額（前年中取得は 1−r/2、以後は 1−r。取得価額の 5% を下限とする）。"""
	r = old_declining_rate(life)
	value = Decimal(int(cost))
	for i in range(levies):
		value = Decimal(floor_yen(value * (1 - r / 2 if i == 0 else 1 - r)))
	return max(int(value), floor_yen(Decimal(int(cost)) * Decimal("0.05")))


def residual_rate(life: int, first: bool) -> Decimal:
	r = old_declining_rate(life)
	return (1 - r / 2) if first else (1 - r)


ERAS = ((date(2019, 5, 1), "令和", 2018), (date(1989, 1, 8), "平成", 1988), (date(1926, 12, 25), "昭和", 1925))


def wareki_month(d: date) -> str:
	"""令和8年4月 の形（元年は「元年」）。"""
	for start, name, offset in ERAS:
		if d >= start:
			y = d.year - offset
			return f"{name}{'元' if y == 1 else y}年{d.month}月"
	return f"{d.year}年{d.month}月"
