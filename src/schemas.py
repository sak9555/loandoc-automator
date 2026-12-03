"""Typed schemas. Everything the extractors return is validated against these."""
from typing import Optional
from pydantic import BaseModel, Field


class Application(BaseModel):
    applicant_name: Optional[str] = None
    pan: Optional[str] = None
    employer: Optional[str] = None
    declared_monthly_income: Optional[float] = Field(None, ge=0)
    loan_amount: Optional[float] = Field(None, ge=0)
    existing_emi: Optional[float] = Field(None, ge=0)
    application_date: Optional[str] = None  # YYYY-MM-DD


class SalarySlip(BaseModel):
    employee_name: Optional[str] = None
    pan: Optional[str] = None
    employer: Optional[str] = None
    pay_month: Optional[str] = None  # YYYY-MM
    gross_salary: Optional[float] = Field(None, ge=0)
    net_salary: Optional[float] = Field(None, ge=0)


class Agreement(BaseModel):
    """Key terms of a loan agreement (the kind of clause extraction banks automate for contract review)."""
    borrower: Optional[str] = None
    principal: Optional[float] = Field(None, ge=0)
    interest_rate_pct: Optional[float] = Field(None, ge=0, le=100)
    rate_type: Optional[str] = None            # "fixed" | "floating"
    tenure_months: Optional[int] = Field(None, ge=0)
    prepayment_penalty_pct: Optional[float] = Field(None, ge=0, le=100)
    late_fee_pct_per_month: Optional[float] = Field(None, ge=0, le=100)
    has_rate_cap: Optional[bool] = None
    has_personal_guarantee: Optional[bool] = None
    has_cross_default: Optional[bool] = None


DOC_MODELS = {"application": Application, "salary_slip": SalarySlip, "agreement": Agreement}
