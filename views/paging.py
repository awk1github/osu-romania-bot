"""
Previous / Next buttons for anything that would not fit in one embed.

`Pager` shows a list of embeds one by one. Lists of lines are cut into
pages with `line_pages`, which keeps every page under Discord's limits.
"""

from __future__ import annotations

from typing import Callable, Sequence

import discord

PAGE_TIMEOUT = 600
EMBED_TEXT_LIMIT = 3800  # description budget, below Discord's 4096


def line_pages(
    lines: Sequence[str],
    build: Callable[[str, int, int], discord.Embed],
    per_page: int = 10,
    limit: int = EMBED_TEXT_LIMIT,
) -> list[discord.Embed]:
    """
    Cut `lines` into pages of at most `per_page` lines and `limit`
    characters. `build(text, page, pages)` makes the embed of a page
    (the first page is 1).
    """

    chunks: list[list[str]] = []
    current: list[str] = []
    size = 0

    for line in lines:
        line = line[:limit]
        extra = len(line) + 1

        if current and (len(current) >= per_page or size + extra > limit):
            chunks.append(current)
            current, size = [], 0

        current.append(line)
        size += extra

    if current:
        chunks.append(current)

    chunks = chunks or [[]]

    return [
        build("\n".join(chunk), index, len(chunks))
        for index, chunk in enumerate(chunks, start=1)
    ]


def _with_page(embed: discord.Embed, page: int, pages: int) -> discord.Embed:
    """A copy of the embed with 'Page x/y' at the end of its footer."""

    copy = discord.Embed.from_dict(embed.to_dict())
    old = embed.footer.text if embed.footer and embed.footer.text else ""
    label = f"Page {page}/{pages}"
    copy.set_footer(text=f"{old} · {label}" if old else label)

    return copy


class Pager(discord.ui.View):
    """Shows `pages` one at a time with ⏮ ◀ ▶ ⏭ buttons."""

    def __init__(
        self,
        pages: Sequence[discord.Embed],
        owner_id: int | None = None,
        timeout: float = PAGE_TIMEOUT,
    ) -> None:
        super().__init__(timeout=timeout)
        self.pages = list(pages) or [discord.Embed(description="Nothing.")]
        self.owner_id = owner_id
        self.index = 0
        self._sync()

    def embed(self) -> discord.Embed:
        return _with_page(
            self.pages[self.index], self.index + 1, len(self.pages)
        )

    def _sync(self) -> None:
        last = len(self.pages) - 1
        self.first.disabled = self.previous.disabled = self.index <= 0
        self.last.disabled = self.next.disabled = self.index >= last
        self.counter.label = f"{self.index + 1}/{len(self.pages)}"

    async def interaction_check(
        self, interaction: discord.Interaction
    ) -> bool:
        if self.owner_id is None or interaction.user.id == self.owner_id:
            return True

        await interaction.response.send_message(
            "Open your own copy to turn the pages.", ephemeral=True
        )

        return False

    async def _show(self, interaction: discord.Interaction, index: int):
        self.index = min(max(index, 0), len(self.pages) - 1)
        self._sync()
        await interaction.response.edit_message(
            embed=self.embed(), view=self
        )

    @discord.ui.button(label="⏮", style=discord.ButtonStyle.secondary)
    async def first(self, interaction, button) -> None:
        await self._show(interaction, 0)

    @discord.ui.button(label="◀", style=discord.ButtonStyle.primary)
    async def previous(self, interaction, button) -> None:
        await self._show(interaction, self.index - 1)

    @discord.ui.button(
        label="1/1", style=discord.ButtonStyle.secondary, disabled=True
    )
    async def counter(self, interaction, button) -> None:
        await interaction.response.defer()

    @discord.ui.button(label="▶", style=discord.ButtonStyle.primary)
    async def next(self, interaction, button) -> None:
        await self._show(interaction, self.index + 1)

    @discord.ui.button(label="⏭", style=discord.ButtonStyle.secondary)
    async def last(self, interaction, button) -> None:
        await self._show(interaction, len(self.pages) - 1)


async def send_pages(
    interaction: discord.Interaction,
    pages: Sequence[discord.Embed],
    *,
    ephemeral: bool = False,
    content: str | None = None,
    owner_only: bool = False,
) -> None:
    """Send the pages: with buttons when there are several."""

    pages = list(pages)
    kwargs = {"ephemeral": ephemeral}

    if content:
        kwargs["content"] = content

    send = (
        interaction.followup.send
        if interaction.response.is_done()
        else interaction.response.send_message
    )

    if len(pages) <= 1:
        await send(embed=pages[0] if pages else discord.Embed(
            description="Nothing to show."
        ), **kwargs)
        return

    view = Pager(pages, interaction.user.id if owner_only else None)
    await send(embed=view.embed(), view=view, **kwargs)
