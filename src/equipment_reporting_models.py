"""Equipment reporting is migrated separately from operational workspace tables."""
from sqlalchemy import JSON, Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import declarative_base

EquipmentReportingBase = declarative_base()


class EquipmentSnapshot(EquipmentReportingBase):
    __tablename__ = "equipment_reporting_snapshots"
    __table_args__ = (
        UniqueConstraint("cycle", "scope_kind", "scope_label", "fingerprint"),
        Index("ix_equipment_snapshot_cycle_scope_date", "cycle", "scope_kind", "scope_label", "as_of"),
    )
    id = Column(Integer, primary_key=True)
    cycle = Column(String(7), nullable=False)
    scope_kind = Column(String(24), nullable=False)
    scope_label = Column(String(120), nullable=False)
    as_of = Column(Date, nullable=False)
    imported_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    imported_by = Column(String(120), nullable=False)
    filename = Column(String(255), nullable=False)
    worksheet = Column(String(140), nullable=False)
    fingerprint = Column(String(64), nullable=False)
    row_count = Column(Integer, nullable=False)
    validation = Column(JSON, nullable=False)
    status = Column(String(24), nullable=False)


class EquipmentWorkOrder(EquipmentReportingBase):
    __tablename__ = "equipment_reporting_work_orders"
    __table_args__ = (
        Index("ix_equipment_wo_store", "snapshot_id", "store"),
        Index("ix_equipment_wo_asm_tech", "snapshot_id", "asm_key", "technician_key"),
        Index("ix_equipment_wo_status", "snapshot_id", "status"),
        Index("ix_equipment_wo_hierarchy", "snapshot_id", "director", "rsm", "asm_key"),
        Index("ix_equipment_wo_equipment", "snapshot_id", "equipment"),
    )
    snapshot_id = Column(ForeignKey("equipment_reporting_snapshots.id"), primary_key=True)
    wo = Column(String(128), primary_key=True)
    store = Column(String(32), nullable=False)
    store_raw = Column(Text, nullable=False)
    description = Column(Text, nullable=False)
    technician = Column(Text, nullable=False)
    technician_key = Column(Text, nullable=False)
    is_person = Column(Boolean, nullable=False)
    asm = Column(Text, nullable=False)
    asm_key = Column(Text, nullable=False)
    rsm = Column(Text, nullable=False)
    director = Column(Text, nullable=False)
    raw_status = Column(Text, nullable=False)
    status = Column(String(32), nullable=False)
    equipment = Column(String(64), nullable=False)
    priority = Column(Text, nullable=False)
    vendor = Column(Text, nullable=False)
    dispatched = Column(Text, nullable=False)
    al = Column(Text, nullable=False)
    ml = Column(Text, nullable=False)
    regional_director = Column(Text, nullable=False)
    zone_vp = Column(Text, nullable=False)


class EquipmentReference(EquipmentReportingBase):
    __tablename__ = "equipment_reporting_references"
    __table_args__ = (Index("ix_equipment_reference_kind_cycle", "kind", "cycle", "id"),)
    id = Column(Integer, primary_key=True)
    kind = Column(String(24), nullable=False)
    cycle = Column(String(7), nullable=False)
    filename = Column(String(255), nullable=False)
    imported_by = Column(String(120), nullable=False)
    imported_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    rows = Column(JSON, nullable=False)


class EquipmentConfiguration(EquipmentReportingBase):
    __tablename__ = "equipment_reporting_configuration"
    id = Column(Integer, primary_key=True)
    settings = Column(JSON, nullable=False)
