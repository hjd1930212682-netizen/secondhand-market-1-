# Author: 郝津德
"""撤掉截图用的演示数据，把库还原成「2 个演示账号 + 2 件在售商品」。

为什么需要这个脚本：`docs/截图操作说明.md` 要求截图里带真实数据——7 条订单覆盖
4 种状态、1 件双图商品、3 条收藏、1 条未读私信。这些账号与商品只在截图期间存在，
截完必须撤掉；否则交付前库里躺着一堆陌生账号，答辩演示首页会出现与报告对不上的
商品，也违背「库内只留 demo_seller / demo_buyer 与 2 件在售商品」的约定。

默认只统计、不删（先看清要动哪些行）；确认无误后加 `--yes` 才真正执行。
删除顺序按外键依赖走：reviews → messages → favorites → orders → goods → users。
上传目录只删「被待删商品引用、且剩余商品不再引用」的图片，不碰其它文件。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import delete, func, or_, select

# 直接跑 `python scripts/clean_screenshots.py` 时，sys.path[0] 是 scripts/，
# 需要把项目根目录补进去才能 import app.*
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import get_settings  # noqa: E402
from app.database import get_session_factory  # noqa: E402
from app.models.category import Category  # noqa: E402
from app.models.favorite import Favorite  # noqa: E402
from app.models.goods import Goods  # noqa: E402
from app.models.message import Message  # noqa: E402
from app.models.order import Order  # noqa: E402
from app.models.review import Review  # noqa: E402
from app.models.user import User  # noqa: E402

# 截图数据集用到的三个账号；demo_seller / demo_buyer 不在其中，故不会被删
SHOT_USERNAMES = ("li_buyer", "zhang_seller", "wang_other")


def _upload_files(images: str) -> list[str]:
    """从 goods.images 的逗号分隔串里取出本地文件名；无参数以外，返回文件名列表。"""
    names = []
    for item in (images or "").split(","):
        item = item.strip()
        if item:
            names.append(item.rsplit("/", 1)[-1])
    return names


def collect(session) -> dict:
    """统计待删数据；session 为数据库会话，返回各类数量与文件名集合。"""
    users = session.scalars(select(User).where(User.username.in_(SHOT_USERNAMES))).all()
    user_ids = [u.id for u in users]
    if not user_ids:
        return {"users": [], "user_ids": [], "goods": [], "orders": [], "reviews": [],
                "messages": 0, "favorites": 0, "files": set()}

    goods = session.scalars(select(Goods).where(Goods.seller_id.in_(user_ids))).all()
    goods_ids = [g.id for g in goods]

    order_cond = [Order.buyer_id.in_(user_ids), Order.seller_id.in_(user_ids)]
    if goods_ids:
        order_cond.append(Order.goods_id.in_(goods_ids))
    orders = session.scalars(select(Order).where(or_(*order_cond))).all()
    order_ids = [o.id for o in orders]

    review_cond = [Review.reviewer_id.in_(user_ids), Review.target_id.in_(user_ids)]
    if order_ids:
        review_cond.append(Review.order_id.in_(order_ids))
    review_ids = session.scalars(select(Review.id).where(or_(*review_cond))).all()

    message_ids = session.scalars(
        select(Message.id).where(or_(Message.sender_id.in_(user_ids), Message.receiver_id.in_(user_ids)))
    ).all()

    fav_cond = [Favorite.user_id.in_(user_ids)]
    if goods_ids:
        fav_cond.append(Favorite.goods_id.in_(goods_ids))
    fav_ids = session.scalars(select(Favorite.id).where(or_(*fav_cond))).all()

    # 只删「即将失去引用」的图片：剩余商品的图一律保留，避免误删 demo 商品的图
    keep = set()
    for (images,) in session.execute(select(Goods.images).where(~Goods.seller_id.in_(user_ids))):
        keep.update(_upload_files(images))
    drop_files = set()
    for g in goods:
        drop_files.update(set(_upload_files(g.images)) - keep)

    return {"users": users, "user_ids": user_ids, "goods": goods, "orders": orders,
            "reviews": review_ids, "messages": len(message_ids), "favorites": len(fav_ids),
            "files": drop_files}


def report(session, data: dict) -> None:
    """把统计结果打到控制台；session 用于查剩余数据，data 为 collect 的返回值。"""
    if not data["user_ids"]:
        print("没有找到截图账号，无需清理。")
        return
    print("待删除：")
    print(f"  账号     {len(data['user_ids'])} 个：{', '.join(u.username for u in data['users'])}")
    print(f"  商品     {len(data['goods'])} 件：{', '.join(g.title for g in data['goods'])}")
    print(f"  订单     {len(data['orders'])} 条：{', '.join(o.order_no for o in data['orders'])}")
    print(f"  评价     {len(data['reviews'])} 条")
    print(f"  消息     {data['messages']} 条")
    print(f"  收藏     {data['favorites']} 条")
    print(f"  上传图片 {len(data['files'])} 个")
    print("删除后应剩：")
    print(f"  账号 {session.scalar(select(func.count()).select_from(User)) - len(data['user_ids'])} 个，"
          f"在售商品 {session.scalar(select(func.count()).select_from(Goods).where(Goods.status == '在售')) - sum(1 for g in data['goods'] if g.status == '在售')} 件")


def purge(session, data: dict) -> None:
    """按外键依赖顺序删除并提交；session 为会话，data 为 collect 的返回值。"""
    if not data["user_ids"]:
        return
    uid = data["user_ids"]
    gid = [g.id for g in data["goods"]]
    oid = [o.id for o in data["orders"]]

    review_cond = [Review.reviewer_id.in_(uid), Review.target_id.in_(uid)]
    if oid:
        review_cond.append(Review.order_id.in_(oid))
    session.execute(delete(Review).where(or_(*review_cond)))

    session.execute(delete(Message).where(or_(Message.sender_id.in_(uid), Message.receiver_id.in_(uid))))

    fav_cond = [Favorite.user_id.in_(uid)]
    if gid:
        fav_cond.append(Favorite.goods_id.in_(gid))
    session.execute(delete(Favorite).where(or_(*fav_cond)))

    order_cond = [Order.buyer_id.in_(uid), Order.seller_id.in_(uid)]
    if gid:
        order_cond.append(Order.goods_id.in_(gid))
    session.execute(delete(Order).where(or_(*order_cond)))

    session.execute(delete(Goods).where(Goods.seller_id.in_(uid)))
    session.execute(delete(User).where(User.id.in_(uid)))
    session.commit()

    upload_dir = get_settings().upload_path
    removed = 0
    for name in sorted(data["files"]):
        path = upload_dir / name
        if path.is_file():
            path.unlink()
            removed += 1
    print(f"已删除 {removed} 个上传图片文件（{upload_dir}）")


def main() -> int:
    """解析参数并执行；返回进程退出码，0 表示成功。"""
    parser = argparse.ArgumentParser(description="清理 docs/截图操作说明.md 用的演示数据")
    parser.add_argument("--yes", action="store_true", help="真正执行删除；不带此参数只统计")
    args = parser.parse_args()

    session = get_session_factory()()
    try:
        data = collect(session)
        report(session, data)
        if not data["user_ids"]:
            return 0
        if not args.yes:
            print("\n以上仅为统计。确认无误后执行：python scripts/clean_screenshots.py --yes")
            return 0
        purge(session, data)
        left_users = session.scalar(select(func.count()).select_from(User))
        left_goods = session.scalar(select(func.count()).select_from(Goods).where(Goods.status == "在售"))
        left_orders = session.scalar(select(func.count()).select_from(Order))
        left_cats = session.scalar(select(func.count()).select_from(Category))
        print(f"清理完成：账号 {left_users}、在售商品 {left_goods}、订单 {left_orders}、分类 {left_cats}")
        return 0
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
