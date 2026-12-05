from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class Login(StatesGroup):
    phone = State()
    code = State()
    password = State()


class AdminBroadcast(StatesGroup):
    confirm = State()
