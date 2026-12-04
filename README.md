# Slack Release Notifier

[![License](https://img.shields.io/github/license/linuxfoundation/slack-release-notifier)](LICENSE)
[![CI](https://github.com/linuxfoundation/slack-release-notifier/actions/workflows/test.yml/badge.svg)](https://github.com/linuxfoundation/slack-release-notifier/actions/workflows/test.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/linuxfoundation/slack-release-notifier/badge)](https://scorecard.dev/viewer/?uri=github.com/linuxfoundation/slack-release-notifier)

Provides rich notifications to a specific Slack channel for releases

### Usage
```yml
name: Publish Release Notice to Slack

on:
  release:
    types:
      # You can add `prereleased` and/or `published` to trigger for release candidates and other release types
      # See https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#release
      - released

jobs:
  publish:
    runs-on: ubuntu-latest
    timeout-minutes: 5

    steps:
    - name: Notify Slack
      id: slack
      with:
        # Project Name
        project_name: "My Project"
        # Slack Bot Token; follow instructions to get one at
        # https://docs.slack.dev/authentication/tokens/
        # with scopes 'channels:read' and 'chat:write'
        slack_bot_token: ${{ secrets.SLACK_BOT_TOKEN }}
        # Slack Channel to post to
        # Note: Each channel listed must have the Slack App connected to the
        # Slack Bot Token above added to it. More information at
        # https://slack.com/help/articles/360001537467-Guide-to-apps-in-Slack#find-apps
        slack_channel: "#release-announcements"
        # Project Logo
        project_logo: "URL TO PROJECT LOGO"
      uses: linuxfoundation/slack-release-notifier@3175c5a526af7aa9ffd458241f9d28de81363b69 # 20261119
```
