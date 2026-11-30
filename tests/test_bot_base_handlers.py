import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.base import StorageKey

from deprecio.bot.handlers.base import (
    handle_back_to_menu,
    handle_cancel,
    handle_cancel_button,
    handle_editions_info,
    handle_empty_message,
    handle_help,
    handle_start,
)
from deprecio.bot.keyboards import get_back_keyboard, get_device_card_keyboard, get_main_menu_keyboard


def _state() -> FSMContext:
    return FSMContext(MemoryStorage(), StorageKey(bot_id=1, chat_id=1, user_id=1))


def test_start_clears_state_and_shows_main_menu():
    async def run():
        state = _state()
        await state.set_state("stale")
        message = SimpleNamespace(answer=AsyncMock())
        await handle_start(message, state)
        assert await state.get_state() is None
        message.answer.assert_awaited_once()
        args, kwargs = message.answer.await_args
        assert "Добро пожаловать" in args[0]
        assert kwargs["parse_mode"] == "Markdown"
        assert kwargs["reply_markup"] == get_main_menu_keyboard()

    asyncio.run(run())


def test_cancel_commands_clear_state_and_reply():
    async def run():
        for handler, expected in (
            (handle_cancel, "Текущая операция отменена."),
            (handle_cancel_button, "Текущая операция отменена."),
        ):
            state = _state()
            await state.set_state("active")
            message = SimpleNamespace(answer=AsyncMock())
            await handler(message, state)
            assert await state.get_state() is None
            args, kwargs = message.answer.await_args
            assert args == (expected,)
            assert kwargs["reply_markup"] == get_main_menu_keyboard()

    asyncio.run(run())


def test_help_and_edition_guides_explain_market_basics():
    async def run():
        for handler, expected in (
            (handle_help, "Статистика IQR"),
            (handle_editions_info, "Китайская версия (CN)"),
        ):
            message = SimpleNamespace(answer=AsyncMock())
            await handler(message)
            args, kwargs = message.answer.await_args
            assert expected in args[0]
            assert kwargs["parse_mode"] == "Markdown"
            assert kwargs["reply_markup"] == get_back_keyboard()

    asyncio.run(run())


def test_empty_message_and_back_to_menu_are_handled():
    async def run():
        message = SimpleNamespace(answer=AsyncMock())
        await handle_empty_message(message)
        assert "отправьте название" in message.answer.await_args.args[0]

        reply = SimpleNamespace(delete=AsyncMock(), answer=AsyncMock())
        callback = SimpleNamespace(message=reply, answer=AsyncMock())
        await handle_back_to_menu(callback)
        reply.delete.assert_awaited_once()
        reply.answer.assert_awaited_once_with("Главное меню:", reply_markup=get_main_menu_keyboard())
        callback.answer.assert_awaited_once()

    asyncio.run(run())


def test_keyboards_include_search_actions_alternatives_and_back():
    menu = get_main_menu_keyboard()
    assert menu.resize_keyboard is True
    assert any(button.text == "🔍 Найти смартфон" for row in menu.keyboard for button in row)

    standard = get_device_card_keyboard("pixel-8")
    favorite = get_device_card_keyboard("pixel-8", is_favorite=True)
    alternatives = get_device_card_keyboard("pixel-8", [("pixel-8a", "Pixel 8a")])
    assert standard.inline_keyboard[0][0].callback_data == "favorite:add:pixel-8"
    assert favorite.inline_keyboard[0][0].callback_data == "favorite:remove:pixel-8"
    assert alternatives.inline_keyboard[-1][0].callback_data == "show_dev:pixel-8a"
    assert get_back_keyboard().inline_keyboard[0][0].callback_data == "menu:main"
