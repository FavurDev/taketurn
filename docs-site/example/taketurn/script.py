from taketurn_host import rule, do, dist, toward, away, around


@rule("When health is low, get a health pack", first=True)
def heal(s):
    if s.player.health < 70 and s.pack and dist(s.player, s.big) > 4:
        return do.move(toward(s.player, s.pack))


@rule("When it's too close, back off")
def back_off(s):
    if dist(s.player, s.big) < 3:
        return do.move(away(s.player, s.big))


@rule("When a roller is near, jump it")
def hop(s):
    if s.player.canJump and any(dist(s.player, one) < 2 for one in s.rollers):
        return do.jump()


@rule("Otherwise, keep moving")
def circle(s):
    return do.move(around(s.player, s.big, keep=6))
