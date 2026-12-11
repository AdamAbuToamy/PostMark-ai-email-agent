"""Repeated local header normalization must not allocate a fresh class per read."""
import unittest
from email import policy
from email.parser import HeaderParser
from email.headerregistry import HeaderRegistry
from unittest.mock import patch
from email_agent.application.subscriptions import normalized_headers, subscription_identity


class HeaderMemoryTests(unittest.TestCase):
    def test_normalization_keeps_strict_parser_results(self):
        fixtures=[
            {'List-ID':'Weekly <weekly.example.test>','List-Unsubscribe':'<https://example.test/leave?topic=one>', 'Subject':'=?utf-8?b?2YXYsdit2KjYpw==?='},
            {'Subject':'שלום — مرحباً','List-ID':'Updates\r\n <updates.example.test>'},
            {'List-ID':'<a.example.test>\r\nBcc: secret@example.test','Subject':'one\ntwo','X-Test':42},
        ]
        import re
        for headers in fixtures:
            expected={}
            for name,value in headers.items():
                if not isinstance(value,str):continue
                value=re.sub(r'\r?\n[ \t]+',' ',value).strip()
                if '\n' in value or '\r' in value:continue
                parsed=HeaderParser(policy=policy.default).parsestr(name+': '+value+'\n\n')
                if not parsed.defects and parsed.get(name) is not None:expected[name.lower()]=str(parsed[name])
            self.assertEqual(normalized_headers(headers),expected)

    def test_repeated_reads_bound_dynamic_header_class_creation(self):
        original=HeaderRegistry.__getitem__;calls=[]
        def record(registry,name):
            calls.append(name);return original(registry,name)
        with patch.object(HeaderRegistry,'__getitem__',record):
            for _ in range(80):
                result=normalized_headers({'X-Postmark-Memory-Test':'synthetic','List-ID':'<weekly.example.test>'})
                self.assertEqual(result['x-postmark-memory-test'],'synthetic')
        self.assertLessEqual(len(calls),2,'Repeated reads created parser classes per message')

    def test_distinct_lists_and_sender_privacy_are_preserved(self):
        a=subscription_identity({'List-ID':'<a.example.test>'},'Sender <sender@example.test>')
        b=subscription_identity({'List-ID':'<b.example.test>'},'Sender <sender@example.test>')
        self.assertNotEqual(a,b)
        x=subscription_identity({'List-Unsubscribe':'<https://example.test/leave?list=a>'},'sender@example.test')
        y=subscription_identity({'List-Unsubscribe':'<https://example.test/leave?list=b>'},'sender@example.test')
        self.assertNotEqual(x,y)
