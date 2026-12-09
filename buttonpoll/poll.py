from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Dict, List, Optional

import discord
from discord.channel import TextChannel
from discord.enums import ButtonStyle
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from .components.poll import PollView
from .vexutils import get_vex_logger

if TYPE_CHECKING:
    from .buttonpoll import ButtonPoll


log = get_vex_logger(__name__)


@dataclass
class PollOption:
    """
    A poll option.
    """

    name: str
    style: ButtonStyle


class Poll:
    """
    A poll object.
    """

    def __init__(
        self,
        unique_poll_id: str,
        guild_id: int,
        channel_id: int,
        question: str,
        description: Optional[str],
        options: List[PollOption],
        allow_vote_change: bool,
        view_while_live: bool,
        send_msg_when_over: bool,
        poll_finish: datetime,
        cog: "ButtonPoll",
        view: "PollView",
        message_id: int = 0,
        multi: bool = False,  # new option, default to avoid breaking old polls
    ):
        self.unique_poll_id = unique_poll_id
        self.guild_id = guild_id
        self.channel_id = channel_id
        self.message_id = message_id  # will be set later
        self.question = question
        self.description = description
        self.options = options
        self.allow_vote_change = allow_vote_change
        self.view_while_live = view_while_live
        self.multi = multi
        self.send_msg_when_over = send_msg_when_over
        self.poll_finish = poll_finish
        self.view = view

        self.cog = cog

        log.trace("poll created: %s", self)

    def __eq__(self, __o: object) -> bool:
        if isinstance(__o, Poll):
            return self.unique_poll_id == __o.unique_poll_id
        return False

    def set_msg_id(self, msg_id: int):
        """Set the message id of the poll, to be used once sent."""
        self.message_id = msg_id

    @classmethod
    def from_dict(cls, data: dict, cog: "ButtonPoll"):
        """
        Create a Poll object from a dict.
        """
        if isinstance(data["poll_finish"], (int, float)):
            finish = datetime.fromtimestamp(data["poll_finish"], tz=timezone.utc)
        else:
            finish = data["poll_finish"]

        cls = cls(
            unique_poll_id=data["unique_poll_id"],
            guild_id=int(data["guild_id"]),
            channel_id=int(data["channel_id"]),
            message_id=int(data["message_id"]),
            question=data["question"],
            description=data["description"],
            options=[PollOption(n, ButtonStyle(s)) for n, s in data["options"].items()],
            allow_vote_change=bool(data["allow_vote_change"]),
            view_while_live=bool(data["view_while_live"]),
            multi=bool(data.get("multi")),
            send_msg_when_over=bool(data["send_msg_when_over"]),
            poll_finish=finish,
            cog=cog,
            view=None,  # type:ignore
        )
        cls.view = PollView(cog.config, cls)

        log.trace("poll created from dict: %s", cls)

        return cls

    def to_dict(self) -> dict:
        data = self
        return {
            "unique_poll_id": data.unique_poll_id,
            "guild_id": str(data.guild_id),
            "channel_id": str(data.channel_id),
            "message_id": str(data.message_id),
            "question": data.question,
            "description": data.description,
            "options": {option.name: option.style.value for option in data.options},
            "allow_vote_change": data.allow_vote_change,
            "view_while_live": data.view_while_live,
            "send_msg_when_over": data.send_msg_when_over,
            "multi": data.multi,
            "poll_finish": data.poll_finish.timestamp(),
        }

    async def get_results(self) -> Dict[str, int]:
        """Get poll results.

        Returns
        -------
        Dict[str, int]
            A dictionary with the key as the poll label and the value as the number of votes.
        """
        results: Dict[str, int] = {}
        for option in self.options:
            results[option.name] = 0

        all_poll_vote_data = await self.cog.config.guild_from_id(self.guild_id).poll_user_choices()
        raw_vote_data = all_poll_vote_data.get(self.unique_poll_id, {})

        for str_option in raw_vote_data.values():
            results[str_option] += 1

        log.trace("poll results: %s", results)

        return results

    async def finish(self):
        """Finish this poll."""
        guild = self.cog.bot.get_guild(self.guild_id)
        if guild is None:
            log.warning(
                f"Guild {self.guild_id} not found. Unable to finish poll {self.unique_poll_id} - "
                "removing"
            )

            async with self.cog.config.guild_from_id(
                self.guild_id
            ).poll_settings() as poll_settings:
                try:
                    del poll_settings[self.unique_poll_id]
                except KeyError:
                    pass
            async with self.cog.config.guild_from_id(
                self.guild_id
            ).poll_user_choices() as poll_user_choices:
                try:
                    del poll_user_choices[self.unique_poll_id]
                except KeyError:
                    pass

            log.trace("invalid poll %s removed", self.unique_poll_id)

            return

        channel = guild.get_channel(self.channel_id)
        if channel is None:
            channel = guild.get_thread(self.channel_id)

        if not isinstance(channel, (TextChannel, discord.Thread)):
            log.warning(
                f"Channel {self.channel_id} does not exist. Removing poll {self.unique_poll_id} "
                "without properly finishing it."
            )

            async with self.cog.config.guild(guild).poll_settings() as poll_settings:
                try:
                    del poll_settings[self.unique_poll_id]
                except KeyError:
                    pass
            async with self.cog.config.guild(guild).poll_user_choices() as poll_user_choices:
                try:
                    del poll_user_choices[self.unique_poll_id]
                except KeyError:
                    pass

            log.trace("invalid poll %s removed", self.unique_poll_id)

            return

        poll_msg = channel.get_partial_message(self.message_id)
        poll_results = await self.get_results()

        sorted_results = {
            k: v for k, v in sorted(poll_results.items(), key=lambda x: x[1], reverse=True)
        }

        if self.send_msg_when_over:
            embed = discord.Embed(
                title="Poll finished",
                colour=await self.cog.bot.get_embed_color(channel),
                description=f"**{self.question}** has finished!",
            )
            embed.add_field(
                name="Results",
                value="\n".join(f"{k}: {v}" for k, v in sorted_results.items()),
                inline=False,
            )
            view = discord.ui.View()
            view.add_item(
                discord.ui.Button(
                    label="Original message", style=ButtonStyle.link, url=poll_msg.jump_url
                )
            )

            if channel.permissions_for(guild.me).attach_files:
                plot = await self.plot()
                if plot is not None:
                    embed.set_image(url="attachment://plot.png")
                    message = await channel.send(embed=embed, file=plot, view=view)
                else:  # no votes, so there's nothing to chart
                    message = await channel.send(embed=embed, view=view)
            else:
                message = await channel.send(embed=embed, view=view)
                log.warning(
                    f"Channel {self.channel_id} does not allow me to attach files. "
                    f"I was unable to attach a pie chart to poll {self.unique_poll_id}."
                )

            view.stop()

            view2 = discord.ui.View()
            view2.add_item(
                discord.ui.Button(
                    label="Poll finished. View results",
                    style=ButtonStyle.link,
                    url=message.jump_url,
                )
            )
            try:
                await poll_msg.edit(view=view2)
            except discord.NotFound:
                log.warning(
                    f"Poll {self.unique_poll_id}'s message was not found in channel "
                    f"{self.channel_id}, so I cannot edit it to see results, the poll will now "
                    "be removed."
                )
                async with self.cog.config.guild(guild).poll_settings() as poll_settings:
                    try:
                        del poll_settings[self.unique_poll_id]
                    except KeyError:
                        pass
                async with self.cog.config.guild(guild).poll_user_choices() as poll_user_choices:
                    try:
                        del poll_user_choices[self.unique_poll_id]
                    except KeyError:
                        pass

                return

        else:
            embed = discord.Embed(
                colour=await self.cog.bot.get_embed_color(channel),
                title=self.question,
                description=self.description or None,
            )

            embed.add_field(
                name="Results",
                value="\n".join(f"{k}: {v}" for k, v in sorted_results.items()),
                inline=False,
            )

            try:
                await poll_msg.edit(embed=embed, content="", view=None)
            except discord.NotFound:
                log.warning(
                    f"Poll {self.unique_poll_id}'s message was not found in channel "
                    f"{self.channel_id}, so I cannot edit it to see results, the poll will now "
                    "be removed."
                )
                async with self.cog.config.guild(guild).poll_settings() as poll_settings:
                    try:
                        del poll_settings[self.unique_poll_id]
                    except KeyError:
                        pass
                async with self.cog.config.guild(guild).poll_user_choices() as poll_user_choices:
                    try:
                        del poll_user_choices[self.unique_poll_id]
                    except KeyError:
                        pass

                return

            log.trace("edited old poll message")

        poll_user_choices = (await self.cog.config.guild(guild).poll_user_choices()).get(
            self.unique_poll_id, {}
        )
        await self.cog.config.guild(guild).historic_poll_settings.set_raw(
            self.unique_poll_id, value=self.to_dict()
        )
        await self.cog.config.guild(guild).historic_poll_user_choices.set_raw(
            self.unique_poll_id, value=poll_user_choices
        )

        async with self.cog.config.guild(guild).poll_settings() as poll_settings:
            try:
                del poll_settings[self.unique_poll_id]
            except KeyError:
                pass
        async with self.cog.config.guild(guild).poll_user_choices() as poll_user_choices:
            try:
                del poll_user_choices[self.unique_poll_id]
            except KeyError:
                pass

        log.trace("Finished poll %s", self.unique_poll_id)

    async def plot(self) -> Optional[discord.File]:
        """Render a pie chart of the results, or return None if there were no votes."""
        results = await self.get_results()
        results = {name: count for name, count in results.items() if count != 0}
        if not results:
            # Matplotlib raises ValueError for a pie where every wedge is zero
            return None

        def _plot() -> discord.File:
            """Render the chart without a browser runtime."""
            fig = Figure(figsize=(8, 5), dpi=100)
            FigureCanvasAgg(fig)
            fig.patch.set_facecolor("#2f3136")
            axis = fig.add_subplot(111)
            axis.set_facecolor("#2f3136")
            axis.pie(
                list(results.values()),
                labels=list(results),
                autopct="%1.1f%%",
                startangle=90,
                # question and option names are user input, so a "$" must not trigger mathtext
                textprops={"color": "white", "fontsize": 12, "parse_math": False},
            )
            axis.set_title(self.question, color="white", fontsize=20, parse_math=False)
            axis.axis("equal")

            buffer = io.BytesIO()
            fig.savefig(buffer, format="png", dpi=100, bbox_inches="tight", facecolor=fig.get_facecolor())
            buffer.seek(0)
            return discord.File(buffer, filename="plot.png")

        return await self.cog.bot.loop.run_in_executor(self.cog.plot_executor, _plot)

    def __str__(self) -> str:
        return str(self.to_dict())
