"""Decline verified friend bounty seal assist popups (协助悬赏封印)."""
from module.atom.image import RuleImage
from module.logger import logger


def _rule(name, roi):
    x, y, w, h = roi
    return RuleImage(
        roi_front=roi, roi_back=(x - 8, y - 8, w + 16, h + 16),
        threshold=0.85, method='Template matching',
        file='./tasks/GlobalGame/ui/' + name + '.png',
    )


TITLE = _rule('seal_assist_title', (528, 42, 262, 52))
REJECT = _rule('seal_assist_reject', (835, 552, 200, 86))


def close_seal_assist_popup(task):
    if not task.appear(TITLE) or not task.appear(REJECT):
        return False
    if task.click(REJECT, interval=1.5):
        logger.info('Decline friend bounty seal assist popup')
    # Keep blocking background actions even while the click interval is pending.
    return True
