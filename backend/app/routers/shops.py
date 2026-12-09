"""Oro uosto parduotuvės, prekės, pardavimai."""
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from ..auth import current_user, require
from ..cache import invalidate
from ..db import db
from ..events import emit
from ..utils import clean, get_or_404, now, oid

router = APIRouter(prefix="/api", tags=["Parduotuvės"])
retail = require("retail")

CATEGORIES = ["duty_free", "food", "cafe", "fashion", "electronics", "books", "pharmacy", "souvenirs"]


class ShopIn(BaseModel):
    name: str
    category: str
    terminal_code: str
    location: str = ""
    tenant_company: str = ""
    opening_hours: str = "05:00-23:00"
    airside: bool = Field(True, description="Ar už saugumo patikros")


class ProductIn(BaseModel):
    sku: str
    name: str
    price: float = Field(gt=0)
    stock: int = Field(ge=0)


class SaleItemIn(BaseModel):
    product_id: str
    quantity: int = Field(ge=1)


class SaleIn(BaseModel):
    items: list[SaleItemIn] = Field(min_length=1)
    payment_method: str = Field("card", pattern="^(card|cash)$")


@router.get("/shops", summary="Parduotuvių sąrašas")
async def list_shops(terminal: str | None = None, category: str | None = None, _=Depends(current_user)):
    q = {}
    if terminal:
        q["terminal_code"] = terminal
    if category:
        q["category"] = category
    return clean(await db.shops.find(q).sort("name").to_list())


@router.post("/shops", status_code=201, summary="Sukurti parduotuvę")
async def create_shop(body: ShopIn, _=Depends(retail)):
    if body.category not in CATEGORIES:
        raise HTTPException(400, f"Kategorija: {', '.join(CATEGORIES)}")
    if not await db.terminals.find_one({"code": body.terminal_code}):
        raise HTTPException(404, "Terminalas nerastas")
    doc = body.model_dump() | {"created_at": now()}
    doc["_id"] = (await db.shops.insert_one(doc)).inserted_id
    return clean(doc)


@router.get("/shops/{shop_id}", summary="Parduotuvė su prekėmis ir darbuotojais")
async def get_shop(shop_id: str, _=Depends(current_user)):
    shop = await get_or_404(db.shops, shop_id, "Parduotuvė")
    shop["products"] = await db.products.find({"shop_id": shop["_id"]}).sort("name").to_list()
    shop["employees"] = await db.employees.find(
        {"employer.id": shop["_id"], "status": "active"}, {"first_name": 1, "last_name": 1, "position": 1}).to_list()
    return clean(shop)


@router.put("/shops/{shop_id}", summary="Atnaujinti parduotuvę")
async def update_shop(shop_id: str, body: ShopIn, _=Depends(retail)):
    await get_or_404(db.shops, shop_id, "Parduotuvė")
    await db.shops.update_one({"_id": oid(shop_id)}, {"$set": body.model_dump()})
    return clean(await db.shops.find_one({"_id": oid(shop_id)}))


@router.post("/shops/{shop_id}/products", status_code=201, summary="Pridėti prekę")
async def create_product(shop_id: str, body: ProductIn, _=Depends(retail)):
    shop = await get_or_404(db.shops, shop_id, "Parduotuvė")
    doc = body.model_dump() | {"shop_id": shop["_id"]}
    try:
        doc["_id"] = (await db.products.insert_one(doc)).inserted_id
    except DuplicateKeyError:
        raise HTTPException(409, "Prekė su tokiu SKU šioje parduotuvėje jau yra")
    return clean(doc)


@router.put("/products/{product_id}", summary="Atnaujinti prekę (kaina, likutis)")
async def update_product(product_id: str, body: ProductIn, _=Depends(retail)):
    await get_or_404(db.products, product_id, "Prekė")
    await db.products.update_one({"_id": oid(product_id)}, {"$set": body.model_dump()})
    return clean(await db.products.find_one({"_id": oid(product_id)}))


@router.get("/products/search", summary="Prekių paieška visose parduotuvėse")
async def search_products(q: str, _=Depends(current_user)):
    rows = await db.products.find({"$text": {"$search": q}}, {"score": {"$meta": "textScore"}}) \
        .sort([("score", {"$meta": "textScore"})]).limit(50).to_list()
    if not rows:  # tekstinis indeksas ieško pilnų žodžių - kitu atveju ieškome dalies žodžio
        rows = await db.products.find({"name": {"$regex": re.escape(q), "$options": "i"}}).limit(50).to_list()
    shops = {s["_id"]: s for s in await db.shops.find({"_id": {"$in": [r["shop_id"] for r in rows]}}).to_list()}
    for r in rows:
        s = shops.get(r["shop_id"])
        r["shop_name"] = s["name"] if s else None
        r["terminal_code"] = s["terminal_code"] if s else None
    return clean(rows)


@router.post("/shops/{shop_id}/sales", status_code=201,
             summary="Užregistruoti pardavimą (atominis likučio mažinimas)")
async def create_sale(shop_id: str, body: SaleIn, user=Depends(retail)):
    shop = await get_or_404(db.shops, shop_id, "Parduotuvė")
    taken: list[tuple] = []
    lines = []
    try:
        for item in body.items:
            # Atominis likučio sumažinimas: pavyks tik jei likutis pakankamas
            p = await db.products.find_one_and_update(
                {"_id": oid(item.product_id), "shop_id": shop["_id"], "stock": {"$gte": item.quantity}},
                {"$inc": {"stock": -item.quantity}},
            )
            if not p:
                raise HTTPException(409, f"Prekės {item.product_id} nėra arba nepakanka likučio")
            taken.append((p["_id"], item.quantity))
            lines.append({"product_id": p["_id"], "name": p["name"], "quantity": item.quantity,
                          "unit_price": p["price"], "amount": round(p["price"] * item.quantity, 2)})
    except HTTPException:
        for pid, qty in taken:  # atšaukiame jau sumažintus likučius
            await db.products.update_one({"_id": pid}, {"$inc": {"stock": qty}})
        raise
    t = now()
    sale = {"shop_id": shop["_id"], "shop_name": shop["name"], "items": lines,
            "total": round(sum(x["amount"] for x in lines), 2), "payment_method": body.payment_method,
            "cashier": user["username"], "ts": t}
    sale["_id"] = (await db.sales.insert_one(sale)).inserted_id
    await emit("sales", *[{"ts": t, "sale_id": str(sale["_id"]), "shop_id": str(shop["_id"]),
                           "shop_name": shop["name"], "category": shop["category"],
                           "terminal": shop["terminal_code"], "product_id": str(x["product_id"]),
                           "product_name": x["name"], "quantity": x["quantity"],
                           "unit_price": x["unit_price"], "amount": x["amount"]} for x in lines])
    await invalidate("dashboard*")
    return clean(sale)


@router.get("/shops/{shop_id}/sales", summary="Paskutiniai parduotuvės pardavimai")
async def list_sales(shop_id: str, limit: int = 50, _=Depends(current_user)):
    return clean(await db.sales.find({"shop_id": oid(shop_id)}).sort("ts", -1).limit(min(limit, 500)).to_list())
