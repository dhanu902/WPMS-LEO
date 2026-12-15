"""Phase 1 Master Data Tables

Revision ID: 0001_phase1_master_data
Revises: 
Create Date: 2026-11-17 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

# revision identifiers, used by Alembic.
revision: str = '0001_phase1_master_data'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Roles & Users
    op.create_table(
        'roles',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('name', sa.String(length=50), nullable=False),
        sa.Column('description', sa.String(length=255), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name')
    )

    op.create_table(
        'users',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('username', sa.String(length=50), nullable=False),
        sa.Column('email', sa.String(length=120), nullable=False),
        sa.Column('password_hash', sa.String(length=255), nullable=False),
        sa.Column('full_name', sa.String(length=100), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('1')),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_users_username', 'users', ['username'], unique=True)
    op.create_index('ix_users_email', 'users', ['email'], unique=True)

    op.create_table(
        'user_roles',
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('role_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['role_id'], ['roles.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id', 'role_id')
    )

    op.create_table(
        'audit_logs',
        # BIGINT on MySQL (unchanged); INTEGER on SQLite so tests auto-increment.
        sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('entity_name', sa.String(length=80), nullable=False),
        sa.Column('entity_id', sa.String(length=64), nullable=False),
        sa.Column(
            'action',
            sa.Enum('INSERT', 'UPDATE', 'DELETE', 'STATUS_TRANSITION', 'PERIOD_CLOSE', name='auditactionenum'),
            nullable=False
        ),
        sa.Column('old_state', sa.JSON(), nullable=True),
        sa.Column('new_state', sa.JSON(), nullable=True),
        sa.Column('ip_address', sa.String(length=45), nullable=True),
        sa.Column('timestamp', sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_audit_entity_lookup', 'audit_logs', ['entity_name', 'entity_id', 'timestamp'])

    # 2. Customers & Vendors
    op.create_table(
        'customers',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('code', sa.String(length=20), nullable=False),
        sa.Column('company_name', sa.String(length=150), nullable=False),
        sa.Column('contact_person', sa.String(length=100), nullable=True),
        sa.Column('email', sa.String(length=120), nullable=True),
        sa.Column('phone', sa.String(length=30), nullable=True),
        sa.Column('billing_address', sa.Text(), nullable=False),
        sa.Column('tax_number', sa.String(length=50), nullable=True),
        sa.Column('payment_terms_days', sa.Integer(), server_default='30', nullable=False),
        sa.Column('credit_limit', sa.Numeric(precision=14, scale=2), server_default='0.00', nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_customers_code', 'customers', ['code'], unique=True)

    op.create_table(
        'vendors',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('code', sa.String(length=20), nullable=False),
        sa.Column('company_name', sa.String(length=150), nullable=False),
        sa.Column('contact_person', sa.String(length=100), nullable=True),
        sa.Column('email', sa.String(length=120), nullable=True),
        sa.Column('phone', sa.String(length=30), nullable=True),
        sa.Column('address', sa.Text(), nullable=False),
        sa.Column('tax_number', sa.String(length=50), nullable=True),
        sa.Column('payment_terms_days', sa.Integer(), server_default='30', nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_vendors_code', 'vendors', ['code'], unique=True)

    # 3. Garment Styles (ondelete='RESTRICT')
    op.create_table(
        'garment_styles',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('customer_id', sa.Integer(), nullable=False),
        sa.Column('style_code', sa.String(length=60), nullable=False),
        sa.Column('style_description', sa.String(length=200), nullable=False),
        sa.Column('garment_type', sa.String(length=50), nullable=False),
        sa.Column('fabric_spec', sa.String(length=150), nullable=True),
        sa.Column('standard_unit_weight_kg', sa.Numeric(precision=6, scale=3), server_default='0.650', nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('customer_id', 'style_code', name='uq_customer_style_code')
    )
    op.create_index('ix_garment_styles_customer_id', 'garment_styles', ['customer_id'])

    # 4. Process Definitions & Machines (sa.Enum for category)
    op.create_table(
        'process_definitions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('code', sa.String(length=30), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column(
            'category',
            sa.Enum('PRE_TREATMENT', 'WASHING', 'DYEING', 'DRY_PROCESS', 'FINISHING', 'CURING', name='processcategoryenum'),
            nullable=False
        ),
        sa.Column('standard_duration_minutes', sa.Integer(), server_default='30', nullable=False),
        sa.Column('standard_liquor_ratio', sa.String(length=15), server_default='1:5', nullable=False),
        sa.Column('standard_temp_celsius', sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code')
    )

    op.create_table(
        'machines',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('code', sa.String(length=20), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('machine_type', sa.String(length=50), nullable=False),
        sa.Column('max_capacity_kg', sa.Numeric(precision=8, scale=2), nullable=False),
        sa.Column('water_flow_rate_lpm', sa.Numeric(precision=8, scale=2), server_default='0.00', nullable=False),
        sa.Column('is_operational', sa.Boolean(), server_default=sa.text('1'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code')
    )

    # 5. Customer Process Rates (ondelete='RESTRICT')
    op.create_table(
        'customer_process_rates',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('customer_id', sa.Integer(), nullable=False),
        sa.Column('process_definition_id', sa.Integer(), nullable=False),
        sa.Column('garment_style_id', sa.Integer(), nullable=True),
        sa.Column('unit_rate_per_piece', sa.Numeric(precision=10, scale=4), nullable=False),
        sa.Column('effective_from', sa.Date(), nullable=False),
        sa.Column('effective_to', sa.Date(), nullable=True),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['garment_style_id'], ['garment_styles.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['process_definition_id'], ['process_definitions.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.CheckConstraint('effective_to IS NULL OR effective_to >= effective_from', name='chk_rate_effective_window')
    )
    op.create_index('idx_rate_effective_search', 'customer_process_rates', ['customer_id', 'process_definition_id', 'effective_from', 'effective_to'])

    # 6. Chemical Inventory & Locations (sa.Enum for category)
    op.create_table(
        'inventory_locations',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('code', sa.String(length=20), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('is_quarantine', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code')
    )

    op.create_table(
        'chemical_items',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('code', sa.String(length=30), nullable=False),
        sa.Column('name', sa.String(length=150), nullable=False),
        sa.Column(
            'category',
            sa.Enum('ENZYME', 'BLEACH', 'DETERGENT', 'ACID_BUFFER', 'SOFTENER', 'RESIN', 'DYESTUFF', 'PUMICE_STONE', 'NEUTRALIZER', 'SPECIALTY_AUXILIARY', name='chemicalcategoryenum'),
            nullable=False
        ),
        sa.Column('uom', sa.String(length=15), nullable=False),
        sa.Column('hazard_class', sa.String(length=50), nullable=True),
        sa.Column('reorder_level', sa.Numeric(precision=12, scale=4), server_default='0.0000', nullable=False),
        sa.Column('current_stock_total', sa.Numeric(precision=14, scale=4), server_default='0.0000', nullable=False),
        sa.Column('moving_avg_unit_cost', sa.Numeric(precision=12, scale=4), server_default='0.0000', nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_chemical_items_code', 'chemical_items', ['code'], unique=True)


def downgrade() -> None:
    op.drop_table('chemical_items')
    op.drop_table('inventory_locations')
    op.drop_table('customer_process_rates')
    op.drop_table('machines')
    op.drop_table('process_definitions')
    op.drop_table('garment_styles')
    op.drop_table('vendors')
    op.drop_table('customers')
    op.drop_table('audit_logs')
    op.drop_table('user_roles')
    op.drop_table('users')
    op.drop_table('roles')
