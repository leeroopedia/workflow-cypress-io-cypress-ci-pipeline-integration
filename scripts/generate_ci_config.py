#!/usr/bin/env python3
"""
CI Configuration Generator

Generates CI provider-specific configuration files for running Cypress tests.
Supports CircleCI, GitHub Actions, GitLab CI, and Jenkins.

Usage:
    python scripts/generate_ci_config.py --provider github-actions
    python scripts/generate_ci_config.py --provider circleci --parallel 4
    python scripts/generate_ci_config.py --provider gitlab-ci --output .gitlab-ci.yml
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# CI template definitions
GITHUB_ACTIONS_TEMPLATE = """\
name: Cypress Tests

on:
  push:
    branches: [main, develop]
  pull_request:
    branches: [main]

jobs:
  cypress-run:
    runs-on: ubuntu-latest
    {strategy_block}
    steps:
      - name: Checkout
        uses: actions/checkout@v4

      - name: Setup Node.js
        uses: actions/setup-node@v4
        with:
          node-version: 20
          cache: npm

      - name: Install dependencies
        run: npm ci

      - name: Cypress run
        uses: cypress-io/github-action@v6
        with:
          browser: {browser}
          {record_args}
          {parallel_args}
        env:
          CYPRESS_RECORD_KEY: ${{{{ secrets.CYPRESS_RECORD_KEY }}}}
"""

CIRCLECI_TEMPLATE = """\
version: 2.1

orbs:
  cypress: cypress-io/cypress@3

workflows:
  test:
    jobs:
      - cypress/run:
          cypress-command: npx cypress run --browser {browser}{record_flag}{parallel_flag}
          {parallelism_block}
          post-steps:
            - store_test_results:
                path: results
            - store_artifacts:
                path: cypress/screenshots
            - store_artifacts:
                path: cypress/videos
"""

GITLAB_CI_TEMPLATE = """\
stages:
  - test

cypress:
  stage: test
  image: cypress/browsers:latest
  {parallel_block}
  script:
    - npm ci
    - npx cypress run --browser {browser}{record_flag}{parallel_flag}
  artifacts:
    when: always
    paths:
      - cypress/screenshots
      - cypress/videos
    reports:
      junit: results/*.xml
  variables:
    CYPRESS_RECORD_KEY: $CYPRESS_RECORD_KEY
"""

JENKINS_TEMPLATE = """\
pipeline {{
    agent {{
        docker {{
            image 'cypress/browsers:latest'
        }}
    }}

    environment {{
        CYPRESS_RECORD_KEY = credentials('cypress-record-key')
    }}

    stages {{
        stage('Install') {{
            steps {{
                sh 'npm ci'
            }}
        }}

        stage('Test') {{
            {parallel_block}
            steps {{
                sh 'npx cypress run --browser {browser}{record_flag}{parallel_flag}'
            }}
        }}
    }}

    post {{
        always {{
            junit 'results/*.xml'
            archiveArtifacts artifacts: 'cypress/screenshots/**,cypress/videos/**', allowEmptyArchive: true
        }}
    }}
}}
"""


def generate_config(
    provider: str,
    browser: str = "chrome",
    record: bool = True,
    parallel: int = 1,
) -> str:
    """Generate CI configuration for the given provider.

    Args:
        provider: CI provider name.
        browser: Browser to use for testing.
        record: Enable Cypress Cloud recording.
        parallel: Number of parallel containers.

    Returns:
        Configuration file content as a string.
    """
    record_flag = " --record" if record else ""
    parallel_flag = " --parallel" if parallel > 1 else ""

    if provider == "github-actions":
        strategy_block = ""
        if parallel > 1:
            strategy_block = f"""strategy:
      fail-fast: false
      matrix:
        containers: [{', '.join(str(i + 1) for i in range(parallel))}]"""

        record_args = "record: true" if record else ""
        parallel_args = "parallel: true" if parallel > 1 else ""

        return GITHUB_ACTIONS_TEMPLATE.format(
            browser=browser,
            strategy_block=strategy_block,
            record_args=record_args,
            parallel_args=parallel_args,
        )

    elif provider == "circleci":
        parallelism_block = f"parallelism: {parallel}" if parallel > 1 else ""
        return CIRCLECI_TEMPLATE.format(
            browser=browser,
            record_flag=record_flag,
            parallel_flag=parallel_flag,
            parallelism_block=parallelism_block,
        )

    elif provider == "gitlab-ci":
        parallel_block = f"parallel: {parallel}" if parallel > 1 else ""
        return GITLAB_CI_TEMPLATE.format(
            browser=browser,
            record_flag=record_flag,
            parallel_flag=parallel_flag,
            parallel_block=parallel_block,
        )

    elif provider == "jenkins":
        parallel_block = ""
        if parallel > 1:
            parallel_block = f"""parallel {{
                {chr(10).join(f"stage('Container {i+1}') {{ steps {{ sh 'npx cypress run --browser {browser}{record_flag} --parallel' }} }}" for i in range(parallel))}
            }}"""

        return JENKINS_TEMPLATE.format(
            browser=browser,
            record_flag=record_flag,
            parallel_flag=parallel_flag,
            parallel_block=parallel_block,
        )

    else:
        raise ValueError(f"Unsupported provider: {provider}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate CI configuration for Cypress tests",
    )
    parser.add_argument(
        "--provider",
        required=True,
        choices=["github-actions", "circleci", "gitlab-ci", "jenkins"],
        help="CI provider to generate configuration for",
    )
    parser.add_argument(
        "--browser",
        default="chrome",
        help="Browser to use (default: chrome)",
    )
    parser.add_argument(
        "--no-record",
        action="store_true",
        help="Disable Cypress Cloud recording",
    )
    parser.add_argument(
        "--parallel",
        type=int,
        default=1,
        help="Number of parallel containers (default: 1)",
    )
    parser.add_argument(
        "--output", "-o",
        default=None,
        help="Output file path (default: stdout)",
    )

    args = parser.parse_args()

    config = generate_config(
        provider=args.provider,
        browser=args.browser,
        record=not args.no_record,
        parallel=args.parallel,
    )

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(config)
        print(f"Configuration written to: {args.output}")
    else:
        print(config)

    return 0


if __name__ == "__main__":
    sys.exit(main())
