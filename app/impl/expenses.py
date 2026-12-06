import os
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from starlette.concurrency import run_in_threadpool

from app.generated.apis.expenses_api_base import BaseExpensesApi
from app.generated.models.error import Error
from app.generated.models.error_error import ErrorError
from app.generated.models.expense import Expense
from app.generated.models.expense_input import ExpenseInput
from fastapi.responses import JSONResponse


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=Error(error=ErrorError(code=code, message=message)).model_dump(),
    )


def _parse_decimal(value: str) -> Decimal:
    """Парсит строку с точкой или запятой в Decimal."""
    return Decimal(value.replace(",", "."))


def _format_decimal(value: Decimal) -> str:
    """Форматирует Decimal в строку с точкой, без лишних нулей."""
    normalized = value.normalize()
    sign, digits, exponent = normalized.as_tuple()
    if exponent >= 0:
        return str(int(normalized))
    return format(normalized, "f")


def _row_to_expense(row: dict) -> Expense:
    return Expense(
        id=row["id"],
        garden_id=row["garden_id"],
        title=row["title"],
        category=row["category"],
        quantity=_format_decimal(row["quantity"]),
        unit=row["unit"],
        price=_format_decimal(row["price"]),
        date=row["date"],
        total_cents=int(row["total_cents"]),
    )


def _list_expenses(
    garden_id: UUID,
    category: str | None,
    var_from: date | None,
    to: date | None,
) -> list[Expense] | JSONResponse:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        garden = conn.execute(
            "SELECT 1 FROM gardens WHERE id = %s", (garden_id,)
        ).fetchone()
        if garden is None:
            return _error_response(404, "NOT_FOUND", "Сад не найден.")

        query = """
            SELECT id, garden_id, title, category, quantity, unit, price,
                   total_cents, date
            FROM expenses
            WHERE garden_id = %s
        """
        params: list = [garden_id]

        if category is not None:
            query += " AND category = %s"
            params.append(category)
        if var_from is not None:
            query += " AND date >= %s"
            params.append(var_from)
        if to is not None:
            query += " AND date <= %s"
            params.append(to)

        query += " ORDER BY date DESC, id"

        rows = conn.execute(query, params).fetchall()
        return [_row_to_expense(r) for r in rows]


def _create_expense(
    garden_id: UUID, expense_input: ExpenseInput
) -> Expense | JSONResponse:
    title = expense_input.title.strip()
    if not title:
        return _error_response(422, "VALIDATION_ERROR", "title не может быть пустым.")

    unit = expense_input.unit.strip()
    if not unit:
        return _error_response(422, "VALIDATION_ERROR", "unit не может быть пустым.")

    try:
        quantity = _parse_decimal(expense_input.quantity)
        if quantity <= 0:
            raise InvalidOperation
    except InvalidOperation:
        return _error_response(
            422, "VALIDATION_ERROR", "quantity должно быть положительным числом."
        )

    try:
        price = _parse_decimal(expense_input.price)
        if price < 0:
            raise InvalidOperation
    except InvalidOperation:
        return _error_response(
            422, "VALIDATION_ERROR", "price должно быть неотрицательным числом."
        )

    # total_cents = round(quantity × price × 100)
    total_cents = int(
        (quantity * price * Decimal(100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    )

    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        garden = conn.execute(
            "SELECT 1 FROM gardens WHERE id = %s", (garden_id,)
        ).fetchone()
        if garden is None:
            return _error_response(404, "NOT_FOUND", "Сад не найден.")

        row = conn.execute(
            """
            INSERT INTO expenses
                (garden_id, title, category, quantity, unit, price, total_cents, date)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id, garden_id, title, category, quantity, unit, price,
                      total_cents, date
            """,
            (
                garden_id,
                title,
                expense_input.category,
                quantity,
                unit,
                price,
                total_cents,
                expense_input.var_date,
            ),
        ).fetchone()

        return _row_to_expense(row)


class ExpensesApi(BaseExpensesApi):
    async def list_expenses(
        self,
        garden_id: UUID,
        category: str | None,
        var_from: date | None,
        to: date | None,
    ) -> list[Expense]:
        return await run_in_threadpool(
            _list_expenses, garden_id, category, var_from, to
        )

    async def create_expense(
        self, garden_id: UUID, expense_input: ExpenseInput
    ) -> Expense:
        return await run_in_threadpool(_create_expense, garden_id, expense_input)