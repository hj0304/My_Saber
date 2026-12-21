# core/management/commands/refresh_data.py
import os
import subprocess
import sys
from datetime import date

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

# data_science 폴더의 스크립트를 실행 순서대로. (스크립트, 설명)
STEPS = [
    ('build_strong_second.py', '타순별 공격력'),
    ('build_pitcher_matrix.py', '선발 투수 승리 확률'),
    ('calc_stabilization.py', '스탯 안정화'),
    ('calc_regression.py', '평균 회귀 검증'),
    ('generate_summary.py', '대시보드 요약'),
    ('import_pitch_data.py', '시뮬레이터 DB'),
    ('build_tunneling.py', '터널링 리그 기준과 검증'),
]


class Command(BaseCommand):
    help = 'Statcast 시즌 데이터를 받아 모든 분석 결과와 시뮬레이터 DB를 다시 만든다.'

    def add_arguments(self, parser):
        parser.add_argument('--year', type=int, default=date.today().year, help='수집할 시즌 (기본: 올해)')
        parser.add_argument('--skip-collect', action='store_true', help='수집은 건너뛰고 이미 받은 파일로 다시 계산만 한다')

    def handle(self, *args, **options):
        steps = list(STEPS)
        if not options['skip_collect']:
            steps.insert(0, (f"collect_data.py {options['year']}", f"{options['year']} 시즌 수집"))

        script_dir = os.path.join(settings.BASE_DIR, 'data_science')
        env = {**os.environ, 'PYTHONUTF8': '1'}  # 스크립트의 이모지 출력이 Windows 콘솔에서 깨지지 않게

        for number, (script, label) in enumerate(steps, start=1):
            self.stdout.write(self.style.MIGRATE_HEADING(f'[{number}/{len(steps)}] {label} ({script})'))
            result = subprocess.run([sys.executable, *script.split()], cwd=script_dir, env=env)
            if result.returncode != 0:
                raise CommandError(f'{script} 실패 (종료 코드 {result.returncode}). 이후 단계는 실행하지 않았습니다.')

        self.stdout.write(self.style.SUCCESS('모든 데이터 갱신 완료'))
